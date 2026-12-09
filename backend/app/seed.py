"""Demo data: `python -m app.seed`. Refused when APP_ENV=production.

`--reset` also creates the database if needed and wipes it first. It only works on
databases whose name ends in _test or _e2e.
"""
import sys
from datetime import date
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text

from . import auth, config, store
from .db import Session, engine
from .models import Reviewer, User

USERS = [  # id, name, email, role, institution, joined
    ("u1", "Priya Raman", "author@demo.org", "author", "IIM Bangalore", "2026-08-12"),
    ("u2", "Daniel Okafor", "daniel.okafor@lse.ac.uk", "author", "London School of Economics", "2026-09-02"),
    ("u3", "Mei Lin", "mei.lin@nus.edu.sg", "author", "National University of Singapore", "2026-09-18"),
    ("u4", "Lucas Becker", "l.becker@wu.ac.at", "author", "WU Vienna", "2026-10-05"),
    ("u5", "Sarah Whitfield", "reviewer@demo.org", "reviewer", "Wharton School", "2026-07-21"),
    ("u7", "Amara Nwosu", "reviewer2@demo.org", "reviewer", "INSEAD", "2026-07-25"),
    ("u6", "Admin", "admin@demo.org", "admin", "Editorial Office", "2026-07-01"),
]

REVIEWERS = [  # id, user id, name, institution, domains, workload, cap
    ("r1", "u5", "Sarah Whitfield", "Wharton School", ["Organizational Behavior", "Leadership", "Consumer Behavior in Brand Consumption and Identification"], 2, 4),
    ("r2", None, "Hiroshi Tanaka", "Hitotsubashi University", ["Strategy", "International Business", "International Business and FDI", "Cultural Differences and Values"], 3, 3),
    ("r3", "u7", "Amara Nwosu", "INSEAD", ["Entrepreneurship", "Innovation", "Technology Adoption and User Behaviour"], 1, 4),
    ("r4", None, "Carlos Medina", "IE Business School", ["Human Resource Management", "Customer Service Quality and Loyalty"], 0, 3),
    ("r5", None, "Elena Petrova", "London Business School", ["Strategy", "Corporate Governance", "Marketing and Advertising Strategies", "Environmental Sustainability in Business"], 2, 5),
    ("r7", None, "Fatima Al-Sayed", "KFUPM", ["International Business", "International Business and FDI"], 1, 3),
    ("r8", None, "Ravi Menon", "IIM Ahmedabad", ["Entrepreneurship", "Family Business", "Digital Marketing and Social Media"], 2, 4),
    ("r11", None, "Grace Mbeki", "University of Cape Town", ["Human Resource Management", "Customer Service Quality and Loyalty"], 1, 3),
]

SUBMISSIONS = [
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


def _refuse_in_production() -> None:
    if config.APP_ENV == "production":
        raise RuntimeError("Demo data is not loaded when APP_ENV=production")


def load() -> bool:
    """Add the demo data to an empty database. Returns False if it already has users."""
    _refuse_in_production()
    with Session() as session:
        if session.scalar(select(User.id).limit(1)):
            return False
        demo_hash = auth.hash_password(auth.PASSWORD)  # one hash for every demo user: this is demo data only
        session.add_all(User(id=i, name=n, email=e, role=r, institution=inst, joined=date.fromisoformat(j),
                             password_hash=demo_hash) for i, n, e, r, inst, j in USERS)
        session.flush()
        session.add_all(Reviewer(id=i, user_id=u, name=n, institution=inst, domains=d, workload=w, cap=c)
                        for i, u, n, inst, d, w, c in REVIEWERS)
        session.flush()
        for sid, author, inst, created, file, size, title, abstract, keywords in SUBMISSIONS:
            body = f"{title}\n{abstract}" if sid == "s3" else f"{title}\n{abstract}\n{EMPIRICAL_BODY}"
            store.create(session, sid=sid, author_id=author, institution=inst, title=title, abstract=abstract,
                         keywords=keywords, file_name=file, size=size, text=body, created=created)
        session.commit()
    return True


def reset() -> None:
    """Recreate a throwaway database from the migrations and load the demo data."""
    _refuse_in_production()
    name = engine.url.database or ""
    if not name.endswith(("_test", "_e2e")):
        raise RuntimeError(f"Refusing to wipe '{name}': only *_test and *_e2e databases can be reset")
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}):
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(Config(Path(__file__).resolve().parent.parent / "alembic.ini"), "head")
    load()


if __name__ == "__main__":
    if "--reset" in sys.argv[1:]:
        reset()
        print("Database reset and demo data loaded")
    else:
        print("Demo data loaded" if load() else "The database already has data; nothing changed")
