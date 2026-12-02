"""AMJ scope check: transparent text rules over the extracted PDF.

AMJ publishes empirical management research; conceptual papers belong in AMR and
education papers in AMLE (architecture.md §3). Two signals, as in §7.2:
- topical fit: SPECTER2 similarity of the paper to the AMJ scope profile
  (scope_profile/amj.json), with the keyword rule as fallback if the model
  cannot load;
- type fit: text rules (methods/results, data, theory, not AMR, not AMLE).
The editor can override any result.
"""
import hashlib
import json
import logging
import os
import re
from pathlib import Path

import numpy as np
import pymupdf as fitz

from . import embeddings

log = logging.getLogger(__name__)
JOURNAL = "amj"  # reference journal; the only profile for now
PROFILE_DIR = Path(__file__).parent / "scope_profile"
THRESHOLD = float(os.environ.get("SCOPE_THRESHOLD", "0.85"))  # set from calibrate_scope.py
RULES_VERSION = "amj-rules-0.2"

MIN_WORDS = 300
MAX_PAGES = 100

MANAGEMENT = {  # label -> pattern
    "management": r"manag(?:ement|ers?|erial)", "organization": r"organi[sz]ations?(?:al)?",
    "employee": r"employees?", "firm": r"firms?", "leadership": r"leader(?:s|ship)?",
    "team": r"teams?", "strategy": r"strateg(?:y|ies|ic)", "entrepreneurship": r"entrepreneur\w*|ventures?",
    "human resources": r"human resources?", "work": r"workplace|job|work engagement",
    "governance": r"corporate|boards? of directors|governance", "stakeholder": r"stakeholders?",
    "supervisor": r"supervisors?", "turnover": r"turnover", "commitment": r"commitment",
}
DATA = {
    "sample": r"sample", "participants": r"participants|respondents|informants", "survey": r"surveys?",
    "interviews": r"interviews?", "archival or panel data": r"archival|panel data|longitudinal data",
    "experiment": r"field (?:study|experiment)|experiment", "sample size": r"[Nn] ?= ?\d+",
}
HEADING = r"^\s*(?:(?:\d+|[IVX]+)\.?\s+)?(?:{})\s*$"
METHODS = HEADING.format(r"(?:research )?(?:methods?|methodology)|data and methods?|methods? and data")
RESULTS = HEADING.format(r"results|findings|analysis and results|results and analysis")
THEORY = r"\btheor(?:y|ies|etical)\b|\bhypothes[ie]s\b"
CONCEPTUAL = r"conceptual (?:model|paper|article|framework)|we (?:develop|propose|advance) a (?:theoretical|conceptual)"
EDUCATION = r"\bclassrooms?\b|\bteaching\b|\bpedagog\w*|\bcurricul\w*|\bmanagement education\b|\bmba (?:students|courses?)\b"


class ExtractionError(ValueError):
    pass


def extract_text(data: bytes) -> str:
    try:
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.page_count > MAX_PAGES:
                raise ExtractionError(f"PDF has more than {MAX_PAGES} pages")
            text = "\n".join(page.get_text() for page in doc)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError("Could not read this PDF. Please re-upload.") from exc
    if len(text.split()) < MIN_WORDS:
        raise ExtractionError(f"Could not extract enough text (under {MIN_WORDS} words). "
                              "Upload the full manuscript as a text PDF, not a scan.")
    return text


def _found(patterns: dict, text: str) -> list[str]:
    return [label for label, p in patterns.items() if re.search(rf"\b(?:{p})\b", text, re.I)]


_profile: dict | None = None


def profile() -> dict:
    """Profile texts plus their vectors, cached on disk per model version and JSON hash."""
    global _profile
    if _profile is None:
        raw = (PROFILE_DIR / f"{JOURNAL}.json").read_bytes()
        data = json.loads(raw)
        passages = data["passages"]
        papers = [p for p in data.get("archive", []) if p.get("abstract")]
        key = hashlib.sha256(raw + embeddings.MODEL_VERSION.encode()).hexdigest()[:16]
        cache = PROFILE_DIR / f"{JOURNAL}.{key}.npz"
        if cache.exists():
            vecs = np.load(cache)
            pv, av = vecs["passages"], vecs["archive"]
        else:
            embeddings.load()
            pv = embeddings.embed(passages)
            av = (embeddings.embed([embeddings.paper_text(p["title"], p["abstract"]) for p in papers])
                  if papers else np.zeros((0, pv.shape[1]), np.float32))
            np.savez(cache, passages=pv, archive=av)
        _profile = {"passages": passages, "papers": papers, "pv": pv, "av": av}
    return _profile


def topical_fit(title: str, abstract: str, opening: str) -> dict:
    """Cosine similarity of the paper to the scope profile. Raises embeddings.Unavailable."""
    prof = profile()
    # Use the PDF opening when the pasted abstract is thin, so the file itself is judged.
    text = abstract if len(abstract.split()) >= 50 else opening
    # Also score the PDF opening alone; the lower result wins, so a pasted title or
    # abstract cannot vouch for an unrelated file.
    vecs = embeddings.embed([embeddings.paper_text(title, text), opening])
    vec = vecs[int(np.argmin((prof["pv"] @ vecs.T).max(axis=0)))]
    ps = prof["pv"] @ vec
    top_p = np.argsort(-ps)[:2]
    passage_score = float(ps.max())
    similar = []
    score = passage_score
    if len(prof["papers"]):
        sims = prof["av"] @ vec
        top_a = np.argsort(-sims)[:3]
        similar = [(prof["papers"][i]["title"], float(sims[i])) for i in top_a]
        score = 0.5 * passage_score + 0.5 * float(sims[top_a].mean())
    return {"score": round(score, 3),
            "passages": [(prof["passages"][i], round(float(ps[i]), 3)) for i in top_p],
            "similar": [(t, round(s, 3)) for t, s in similar]}


def assess(title: str, abstract: str, body: str) -> dict:
    head = f"{title}\n{abstract}"
    # The opening of the PDF itself, so a pasted abstract cannot vouch for an unrelated file.
    opening = " ".join(body.split()[:400])
    head_terms, pdf_terms = _found(MANAGEMENT, opening), _found(MANAGEMENT, body)
    data_terms = _found(DATA, body)
    has_methods = bool(re.search(METHODS, body, re.I | re.M))
    has_results = bool(re.search(RESULTS, body, re.I | re.M))
    conceptual = bool(re.search(CONCEPTUAL, f"{head}\n{opening}", re.I))
    education = bool(re.search(EDUCATION, f"{head}\n{opening}", re.I))

    keyword_ok = len(head_terms) >= 2 and len(pdf_terms) >= 4
    keyword_detail = ", ".join(pdf_terms) or "no management terms"
    extra: list[str] = []
    try:
        fit = topical_fit(title, abstract, opening)
        topic = ("Topical fit (SPECTER2)", fit["score"] >= THRESHOLD,
                 f"similarity {fit['score']:.3f}, threshold {THRESHOLD:.3f}")
        extra = ([f"Nearest scope passage ({s:.3f}): {p}" for p, s in fit["passages"]]
                 + [f"Similar AMJ paper ({s:.3f}): {t}" for t, s in fit["similar"]]
                 + [f"Management terms: {keyword_detail}"])
        model = f"{embeddings.MODEL_VERSION}+{RULES_VERSION}"
        topical_score = fit["score"]
    except embeddings.Unavailable as exc:
        log.warning("%s; using keyword fallback", exc)
        fit = None
        topic = ("Management topic (keyword fallback, SPECTER2 unavailable)", keyword_ok, keyword_detail)
        model, topical_score = RULES_VERSION, None

    checks = [  # name, passed, detail
        topic,
        ("Methods and results sections", has_methods and has_results,
         f"methods {'found' if has_methods else 'missing'}, results {'found' if has_results else 'missing'}"),
        ("Empirical data", len(data_terms) >= 2, ", ".join(data_terms) or "no data described"),
        ("Theory or hypotheses", bool(re.search(THEORY, body, re.I)), "required for an AMJ contribution"),
        ("Not purely conceptual (AMR)", not conceptual or (has_methods and len(data_terms) >= 2),
         "conceptual wording found" if conceptual else "no conceptual wording"),
        ("Not education-focused (AMLE)", not education,
         "teaching or classroom wording found" if education else "no education wording"),
    ]
    failed = [name for name, ok, _ in checks if not ok]
    return {
        "flagged": bool(failed),
        "score": round((len(checks) - len(failed)) / len(checks), 2),
        "summary": f"Recommend OUT_OF_SCOPE: failed {'; '.join(failed)}" if failed else "Recommend IN_SCOPE",
        "evidence": [f"{'PASS' if ok else 'FAIL'}: {name} ({detail})" for name, ok, detail in checks] + extra,
        "topicalScore": topical_score,
        "nearestPassages": fit["passages"] if fit else [],
        "similarPapers": fit["similar"] if fit else [],
        "model": model,
    }
