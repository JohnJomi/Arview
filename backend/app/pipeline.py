"""Workflow state machine and mock stages/agents (architecture.md §7-8).

Scores are deterministic stand-ins, not model output. Phrases in the title or
abstract steer a submission into a human checkpoint so each branch can be shown.
Agents only recommend: every flagged state needs an editor action to leave.
"""
import hashlib
from datetime import datetime, timezone

MODEL = "mock-0.1"
STAGES = ["scope", "plagiarism", "classification", "reviewers"]

# The state in which each stage waits for the editor.
GATE = {
    "SCOPE_FLAGGED": "scope",
    "PLAGIARISM_FLAGGED": "plagiarism",
    "CLASSIFICATION_REVIEW": "classification",
    "SHORTLIST_PENDING": "reviewers",
}

SCOPE_TRIGGERS = ("conceptual", "theoretical framework", "classroom", "teaching")
SIMILARITY_TRIGGERS = ("replication", "our earlier", "extends our")
LOW_CONSENSUS_TRIGGERS = ("interdisciplinary", "cross-disciplinary")

REVIEWERS = [  # id, name, institution, domains, workload, cap
    ("r1", "Sarah Whitfield", "Wharton School", ["Organizational Behavior", "Leadership"], 2, 4),
    ("r2", "Hiroshi Tanaka", "Hitotsubashi University", ["Strategy", "International Business"], 3, 3),
    ("r3", "Amara Nwosu", "INSEAD", ["Entrepreneurship", "Innovation"], 1, 4),
    ("r4", "Carlos Medina", "IE Business School", ["Human Resource Management"], 0, 3),
    ("r5", "Elena Petrova", "London Business School", ["Strategy", "Corporate Governance"], 2, 5),
    ("r7", "Fatima Al-Sayed", "KFUPM", ["International Business"], 1, 3),
    ("r8", "Ravi Menon", "IIM Ahmedabad", ["Entrepreneurship", "Family Business"], 2, 4),
    ("r11", "Grace Mbeki", "University of Cape Town", ["Human Resource Management"], 1, 3),
]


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


def _record(sub, stage, actor, score, flagged, summary, tools, evidence):
    sub["runs"].append({
        "stage": stage, "score": score, "flagged": flagged, "summary": summary,
        "tools": tools, "evidence": evidence, "modelVersion": MODEL, "ts": now(),
    })
    audit(sub, actor, f"{stage}: {'escalated to editor' if flagged else 'passed'}", summary)


def run_scope(sub) -> bool:
    flagged = _has(sub, SCOPE_TRIGGERS)
    score = _score(sub, "scope", 0.31, 0.52) if flagged else _score(sub, "scope", 0.74, 0.92)
    _record(sub, "scope", "Scope matcher", score, flagged,
            "Recommend OUT_OF_SCOPE: looks conceptual or education-focused" if flagged
            else "Recommend IN_SCOPE",
            ["SPECTER2 similarity", "type-fit rules"],
            [f"Similarity to journal scope profile: {score}",
             "Type-fit: no empirical data signal" if flagged else "Type-fit: methods and results signals present"])
    return flagged


def run_plagiarism(sub) -> bool:
    flagged = _has(sub, SIMILARITY_TRIGGERS)
    raw = _score(sub, "sim", 0.38, 0.55) if flagged else _score(sub, "sim", 0.06, 0.18)
    adjusted = round(raw - 0.04, 2)
    _record(sub, "plagiarism", "Plagiarism Agent", adjusted, flagged,
            "Adjusted similarity above threshold" if flagged else "Adjusted similarity below threshold",
            ["Turnitin (unlicensed, skipped)", "local similarity"],
            [f"Raw similarity: {raw:.0%}", f"Adjusted (references and quotes excluded): {adjusted:.0%}",
             "Threshold: 25%"])
    return flagged


def run_classification(sub) -> bool:
    flagged = _has(sub, LOW_CONSENSUS_TRIGGERS)
    domains = ["Strategy", "Entrepreneurship", "Human Resource Management",
               "International Business", "Organizational Behavior"]
    text = f"{sub['title']} {sub['abstract']} {' '.join(sub['keywords'])}".lower()
    hints = {"Strategy": ("strateg", "board", "governance"), "Entrepreneurship": ("founder", "venture", "entrepreneur"),
             "Human Resource Management": ("hr ", "turnover", "commitment", "gig"),
             "International Business": ("international", "emerging market"),
             "Organizational Behavior": ("team", "voice", "psychological", "employee")}
    pick = max(domains, key=lambda d: sum(w in text for w in hints[d]))
    conf = _score(sub, "cls", 0.38, 0.55) if flagged else _score(sub, "cls", 0.76, 0.93)
    sub["labels"] = {"subdomains": [pick], "keywords": sub["keywords"]}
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
    for rid, name, inst, domains, load, cap in REVIEWERS:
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
