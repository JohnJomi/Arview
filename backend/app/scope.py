"""AMJ scope check: transparent text rules over the extracted PDF.

AMJ publishes empirical management research; conceptual papers belong in AMR and
education papers in AMLE (architecture.md §3). These are keyword rules, not a
trained model: SPECTER2 topical similarity is still to be added. The editor can
override any result.
"""
import re

import pymupdf as fitz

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

    checks = [  # name, passed, detail
        ("Management topic", len(head_terms) >= 2 and len(pdf_terms) >= 4,
         ", ".join(pdf_terms) or "no management terms"),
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
        "evidence": [f"{'PASS' if ok else 'FAIL'}: {name} ({detail})" for name, ok, detail in checks],
    }
