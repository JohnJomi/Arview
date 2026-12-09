"""Workflow state machine and mock stages/agents (architecture.md §7-8).

Works on a store.Record: the submission dict, with `.text` and the reviewer `.pool`.

The scope stage runs SPECTER2 similarity plus text rules on the extracted PDF (see scope.py). The other
stages use deterministic stand-in scores, and phrases in the title or abstract
steer them into a human checkpoint so each branch can be shown.
Agents only recommend: every flagged state needs an editor action to leave.
"""
import hashlib
import logging
from datetime import datetime, timezone

from . import classifier, config, embeddings, scope, taxonomy, turnitin
from .storage import files

log = logging.getLogger(__name__)

MODEL = "mock-0.1"
STAGES = ["scope", "plagiarism", "classification", "reviewers"]

# The state in which each stage waits for the editor.
GATE = {
    "SCOPE_FLAGGED": "scope",
    "PLAGIARISM_FLAGGED": "plagiarism",
    "CLASSIFICATION_REVIEW": "classification",
    "SHORTLIST_PENDING": "reviewers",
}

SIMILARITY_TRIGGERS = ("replication", "our earlier", "extends our")
LOW_CONSENSUS_TRIGGERS = ("interdisciplinary", "cross-disciplinary")

def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _score(sub: dict, salt: str, lo: float, hi: float) -> float:
    h = int(hashlib.sha256(f"{salt}:{sub['title']}".encode()).hexdigest()[:8], 16)
    return round(lo + (hi - lo) * h / 0xFFFFFFFF, 2)


def _has(sub: dict, words) -> bool:
    text = f"{sub['title']} {sub['abstract']}".lower()
    return any(w in text for w in words)


def audit(sub: dict, actor: str, event: str, detail: str = "") -> None:
    """Append-only: nothing in the app edits or removes entries."""
    sub["audit"].append({"ts": now(), "actor": actor, "event": event, "detail": detail})


def _record(sub, stage, actor, score, flagged, summary, tools, evidence, model=MODEL):
    sub["runs"].append({
        "stage": stage, "score": score, "flagged": flagged, "summary": summary,
        "tools": tools, "evidence": evidence, "modelVersion": model, "ts": now(),
    })
    audit(sub, actor, f"{stage}: {'escalated to editor' if flagged else 'passed'}", summary)


def run_scope(sub) -> bool:
    r = scope.assess(sub["title"], sub["abstract"], sub.text)
    _record(sub, "scope", "Scope matcher", r["score"], r["flagged"], r["summary"],
            ["PDF text extraction", "SPECTER2 topical similarity", "AMJ type-fit rules"],
            r["evidence"], model=r["model"])
    return r["flagged"]


def run_plagiarism(sub) -> bool:
    """Turnitin when it has been switched on, otherwise the stand-in below."""
    return run_plagiarism_turnitin(sub) if config.TURNITIN_ENABLED else run_plagiarism_mock(sub)


def _stored_pdf(sub) -> bytes | None:
    """The latest uploaded PDF, or None for a paper that has none (seed papers)."""
    row = getattr(sub, "row", None)
    latest = row.files[-1] if row is not None and row.files else None
    return files.read(latest.storage_key) if latest is not None and latest.storage_key else None


def run_plagiarism_turnitin(sub, transport=None) -> bool:
    """Never passes a paper it could not check: a failure, a missing PDF or a high score all go to the editor."""
    tools = ["Turnitin Core API"]
    threshold = config.TURNITIN_THRESHOLD

    def escalate(summary: str, evidence: list[str]) -> bool:
        _record(sub, "plagiarism", "Plagiarism Agent", None, True, summary, tools,
                evidence + ["Check this paper for similarity by hand"], model="turnitin-tca")
        return True

    try:
        pdf = _stored_pdf(sub)
        if pdf is None:
            return escalate("Turnitin could not check this paper: no PDF is stored", [])
        result = turnitin.from_config(transport).check(ref=turnitin.opaque_ref(), pdf=pdf)
    except turnitin.TurnitinError as exc:
        return escalate(f"Turnitin check failed: {exc}", [])
    except OSError:
        return escalate("Turnitin could not check this paper: the stored PDF could not be read", [])
    except Exception:  # noqa: BLE001  A failed check must never pass or abort the upload: the editor decides.
        log.exception("Unexpected error in the Turnitin plagiarism check")  # the detail stays in the log
        return escalate("Turnitin could not check this paper: an unexpected error occurred", [])
    flagged = result.score >= threshold
    _record(sub, "plagiarism", "Plagiarism Agent", result.score, flagged,
            "Turnitin similarity at or above threshold" if flagged else "Turnitin similarity below threshold", tools,
            [f"Turnitin overall match: {result.score:.0%}", "Quotes and bibliography excluded",
             f"Threshold: {threshold:.0%}", f"Turnitin submission: {result.submission_id}"], model="turnitin-tca")
    return flagged


def run_plagiarism_mock(sub) -> bool:
    flagged = _has(sub, SIMILARITY_TRIGGERS)
    raw = _score(sub, "sim", 0.38, 0.55) if flagged else _score(sub, "sim", 0.06, 0.18)
    adjusted = round(raw - 0.04, 2)
    _record(sub, "plagiarism", "Plagiarism Agent", adjusted, flagged,
            "Adjusted similarity above threshold" if flagged else "Adjusted similarity below threshold",
            ["Turnitin (unlicensed, skipped)", "local similarity"],
            [f"Raw similarity: {raw:.0%}", f"Adjusted (references and quotes excluded): {adjusted:.0%}",
             "Threshold: 25%"])
    return flagged


def _needs_hand(sub, suggested: list[str]) -> None:
    """Leave the labels empty: the editor must pick them. The model's guess is kept as a hint."""
    sub["labels"] = {"subdomains": [], "suggested": suggested, "needsManual": True, "keywords": sub["keywords"]}


def run_classification(sub) -> bool:
    """A trained model when a person has promoted one, otherwise the stand-in below.

    The model is only trusted when its ensemble agrees and is confident (the threshold was chosen on held-out
    papers when it was trained). Otherwise no label is filled in and the editor assigns it by hand."""
    try:
        r = classifier.predict(sub["title"], sub["abstract"])
    except (classifier.Unavailable, embeddings.Unavailable):
        return run_classification_mock(sub)
    names = ", ".join(r["labels"])
    if r["consensus"]:
        sub["labels"] = {"subdomains": r["labels"], "suggested": r["labels"], "needsManual": False,
                         "keywords": sub["keywords"]}
        # Suggest-only (architecture.md §7.4): the editor reviews every paper's labels until auto-accept is on.
        flagged = not config.CLASSIFIER_AUTO_ACCEPT
        summary = f"Models agree on {names}"
    else:
        _needs_hand(sub, r["labels"])
        flagged = True
        summary = f"Not confident (best guess {names}, {r['confidence']:.0%}): assign the subdomain by hand"
    evidence = [f"{label}: {score:.0%}" for label, score in sorted(r["scores"].items(), key=lambda kv: -kv[1])]
    evidence += [f"{m}: {', '.join(labels)}" for m, labels in r["per_model"].items()]
    evidence.append("Models agree with high confidence: labels accepted without review" if not flagged
                    else "Suggestion only: an editor reviews every paper's labels" if r["consensus"]
                    else "Not confident: no label was filled in; the editor assigns it")
    _record(sub, "classification", "Classification Agent", r["confidence"], flagged, summary,
            ["SPECTER2 embeddings", "LogReg", "MLP", "Gradient boosting"], evidence, model=r["version"])
    return flagged


def run_classification_mock(sub) -> bool:
    flagged = _has(sub, LOW_CONSENSUS_TRIGGERS)
    # The stand-in only knows the original five areas; it can only name those the taxonomy still has.
    domains = [d for d in ("Strategy", "Entrepreneurship", "Human Resource Management",
                           "International Business", "Organizational Behavior") if d in taxonomy.subdomains()]
    if not domains:
        _needs_hand(sub, [])
        _record(sub, "classification", "Classification Agent", 0.0, True,
                "No trained model for this subdomain list: assign the subdomain by hand",
                ["Keyword stand-in (no match)"], ["Promote a trained model to get suggestions"])
        return True
    text = f"{sub['title']} {sub['abstract']} {' '.join(sub['keywords'])}".lower()
    hints = {"Strategy": ("strateg", "board", "governance"), "Entrepreneurship": ("founder", "venture", "entrepreneur"),
             "Human Resource Management": ("hr ", "turnover", "commitment", "gig"),
             "International Business": ("international", "emerging market"),
             "Organizational Behavior": ("team", "voice", "psychological", "employee")}
    pick = max(domains, key=lambda d: sum(w in text for w in hints[d]))
    if len(domains) < len(hints):
        # The subdomain list was changed, so the stand-in cannot be trusted: keep its guess as a hint only.
        _needs_hand(sub, [pick])
        _record(sub, "classification", "Classification Agent", 0.0, True,
                f"No trained model for this subdomain list (keyword hint {pick}): assign the subdomain by hand",
                ["Keyword stand-in (partial match)"], ["Promote a trained model to get suggestions"])
        return True
    conf = _score(sub, "cls", 0.38, 0.55) if flagged else _score(sub, "cls", 0.76, 0.93)
    sub["labels"] = {"subdomains": [pick], "suggested": [pick], "needsManual": False, "keywords": sub["keywords"]}
    _record(sub, "classification", "Classification Agent", conf, flagged,
            f"Models disagree; suggested {pick}" if flagged else f"Consensus on {pick}",
            ["LogReg", "MLP"] + (["XGBoost (called to break tie)"] if flagged else []),
            [f"Mean confidence: {conf}", "Classifiers not yet retrained on management data: suggestion only"])
    return flagged


def run_reviewers(sub) -> bool:
    wanted = set(sub.get("labels", {}).get("subdomains", []))
    ranked, excluded = [], []
    home = sub.get("institution", "").strip().casefold()
    if not home:
        excluded.append("No institution on file: check conflicts of interest by hand")
    declined = {a["reviewerId"] for a in sub["assignments"] if a["status"] == "declined"}
    for rid, name, inst, domains, load, cap in sub.pool:
        if home and inst.strip().casefold() == home:
            excluded.append(f"{name}: same institution (COI)")
        elif load >= cap:
            excluded.append(f"{name}: at workload cap {load}/{cap}")
        else:
            fit = _score(sub, rid, 0.40, 0.65) + (0.30 if wanted & set(domains) else 0)
            ranked.append({"id": rid, "name": name, "institution": inst, "domains": domains,
                           "score": round(fit, 2), "workload": f"{load}/{cap}"})
    # Offer decliners again only when nobody else is eligible.
    fresh = [r for r in ranked if r["id"] not in declined]
    if declined and fresh:
        excluded += [f"{r['name']}: declined this paper" for r in ranked if r["id"] in declined]
        ranked = fresh
    elif declined:
        excluded.append("Every eligible reviewer has declined: listed again for a second approach")
    sub["shortlist"] = sorted(ranked, key=lambda r: -r["score"])
    _record(sub, "reviewers", "Reviewer Agent", None, True,
            "Ranked shortlist ready; invitations wait for editor approval",
            ["rank", "COI check", "workload"], excluded or ["No reviewers excluded"])
    return True


RUNNERS = {"scope": run_scope, "plagiarism": run_plagiarism,
           "classification": run_classification, "reviewers": run_reviewers}
FLAG_STATE = {stage: state for state, stage in GATE.items()}


def advance(sub: dict, start: str) -> None:
    """Run stages from `start` until one needs the editor."""
    for stage in STAGES[STAGES.index(start):]:
        if RUNNERS[stage](sub):
            sub["state"] = FLAG_STATE[stage]
            return


def invite_next(sub: dict) -> None:
    used = {a["reviewerId"] for a in sub["assignments"]}
    for r in sub["shortlist"]:
        if r["id"] not in used:
            sub["assignments"].append({"reviewerId": r["id"], "name": r["name"], "status": "invited"})
            audit(sub, "Reviewer Agent", "invitation sent (simulated)", r["name"])
            return
    audit(sub, "Reviewer Agent", "escalated to editor", "Approved shortlist exhausted")
