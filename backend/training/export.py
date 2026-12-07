"""Export editor-confirmed labels as training data: python -m training.export [--out FILE] [--summary]

Takes the latest decision per paper from `correction_labels` (architecture.md §11): a paper is one training
example, and a newer file version's decision replaces an older one. The file holds manuscript text, so it is
written for the owner only, replacing any existing file atomically, and lives in a git-ignored folder.
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from app.db import Session
from app.models import CorrectionLabel, ManuscriptFile, Submission

DATA = Path(__file__).parent / "data"


def latest(session) -> list[tuple]:
    """(label row, submission, file) for the newest decision on each paper."""
    rows = session.execute(
        select(CorrectionLabel, Submission, ManuscriptFile)
        .join(Submission, Submission.id == CorrectionLabel.submission_id)
        .join(ManuscriptFile, ManuscriptFile.id == CorrectionLabel.file_id)
        .where(CorrectionLabel.field == "subdomains")
        .order_by(CorrectionLabel.id)).all()
    newest = {}
    for label, sub, file in rows:  # later rows replace earlier ones
        newest[label.submission_id] = (label, sub, file)
    return list(newest.values())


def summary(session) -> dict:
    """Papers per subdomain, and how often editors left the model's labels unchanged, by model version."""
    per_label, by_version, total = Counter(), defaultdict(lambda: [0, 0]), 0
    for label, _, _ in latest(session):
        total += 1
        per_label.update(label.human_value)
    for (label,) in session.execute(select(CorrectionLabel).where(CorrectionLabel.field == "subdomains")):
        counts = by_version[label.model_version]
        counts[0] += 1
        counts[1] += set(label.ai_value) == set(label.human_value)
    return {"papers": total, "per_subdomain": dict(per_label),
            "unchanged_by_model": {v: {"decisions": n, "unchanged": k, "unchanged_rate": round(k / n, 3)}
                                   for v, (n, k) in by_version.items()}}


def export(session, out: Path) -> int:
    rows = latest(session)
    out.parent.mkdir(parents=True, exist_ok=True)
    # A private temporary file, then a rename: mode 0600 even if `out` already exists with looser permissions,
    # and nobody ever sees a half-written export.
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for label, sub, _ in rows:
                f.write(json.dumps({
                    "title": sub.title, "abstract": sub.abstract, "subdomains": label.human_value,
                    "year": sub.created_at.year, "source": "editor", "submission_id": sub.id,
                    "model_version": label.model_version}, ensure_ascii=False) + "\n")
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return len(rows)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--summary", action="store_true", help="print counts instead of writing a file")
    args = ap.parse_args(argv)
    with Session() as session:
        if args.summary:
            print(json.dumps(summary(session), indent=2))
            return 0
        out = args.out or DATA / f"editor-labels-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.jsonl"
        n = export(session, out)
    print(f"Wrote {n} labelled paper(s) to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
