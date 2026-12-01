from . import pipeline

SEED = [
    ("s1", "u2", "London School of Economics", "2026-09-14T10:20:00Z", "okafor_psych_safety.pdf", 1_840_000,
     "Psychological Safety and Voice in Distributed Teams: A Multilevel Field Study",
     "Drawing on survey data from 212 teams across 14 firms, we examine how psychological safety shapes employee voice when teams work remotely.",
     ["psychological safety", "voice", "remote work"]),
    ("s2", "u3", "National University of Singapore", "2026-10-21T08:05:00Z", "lin_founder_identity.pdf", 2_310_000,
     "Founder Identity and Pivot Decisions in Early-Stage Ventures",
     "An interdisciplinary study using longitudinal data on 340 Singaporean startups shows that founder identity predicts the timing of strategic pivots.",
     ["entrepreneurship", "founder identity", "pivots"]),
    ("s3", "u4", "WU Vienna", "2026-10-30T15:42:00Z", "becker_board_attention.pdf", 980_000,
     "A Conceptual Model of Board Attention Allocation",
     "We develop a theoretical framework explaining how corporate boards allocate attention across competing strategic issues.",
     ["corporate governance", "attention", "boards"]),
    ("s4", "u1", "IIM Bangalore", "2026-11-03T09:12:00Z", "raman_algorithmic_mgmt.pdf", 1_420_000,
     "Algorithmic Management and Gig Worker Commitment",
     "This replication across three studies with platform workers in India tests how algorithmic control affects commitment and turnover intentions.",
     ["algorithmic management", "gig economy", "commitment"]),
]


# Seed papers have no PDF, so they get stand-in text for the scope rules.
EMPIRICAL_BODY = """Theory and hypotheses
Management theory suggests these relationships in organizations, teams and firms.
Methods
We surveyed employees and managers; participants formed the sample (N = 200).
Results
The hypotheses were supported."""


def build() -> dict:
    subs = {}
    for sid, author, inst, created, file, size, title, abstract, keywords in SEED:
        body = f"{title}\n{abstract}" if sid == "s3" else f"{title}\n{abstract}\n{EMPIRICAL_BODY}"
        sub = new_submission(sid, author, inst, title, abstract, keywords, file, size, body, created)
        subs[sid] = sub
    return subs


def new_submission(sid, author, inst, title, abstract, keywords, file, size, text, created=None) -> dict:
    pipeline.TEXTS[sid] = text
    sub = {"id": sid, "journalId": "amj", "authorId": author, "institution": inst, "title": title,
           "abstract": abstract, "keywords": keywords, "fileName": file, "fileSize": size,
           "createdAt": created or pipeline.now(), "state": "SUBMITTED",
           "runs": [], "audit": [], "shortlist": [], "assignments": []}
    pipeline.audit(sub, "Author", "submitted", file)
    pipeline.advance(sub, "scope")
    return sub
