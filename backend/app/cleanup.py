"""Remove stored PDFs that no committed row points at: `python -m app.cleanup [--dry-run]`.

An upload keeps its file when the outcome of its COMMIT is unknown, so such files can
be left behind. Only files older than GRACE are considered, so an upload that is still
between saving its file and committing its row is never touched.
"""
import argparse

from sqlalchemy import select

from .db import Session
from .models import ManuscriptFile
from .storage import LocalStorage, files

GRACE = 3600  # seconds


def orphans(session, storage: LocalStorage = files, grace: float = GRACE) -> list[str]:
    candidates = storage.keys_older_than(grace)
    if not candidates:
        return []
    used = set(session.scalars(select(ManuscriptFile.storage_key)
                               .where(ManuscriptFile.storage_key.in_(candidates))))
    return [k for k in candidates if k not in used]


def sweep(storage: LocalStorage = files, grace: float = GRACE, dry_run: bool = False) -> list[str]:
    with Session() as session:
        found = orphans(session, storage, grace)
    if not dry_run:
        for key in found:
            storage.delete(key)
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list the files without removing them")
    args = parser.parse_args()
    removed = sweep(dry_run=args.dry_run)
    print(f"{'Would remove' if args.dry_run else 'Removed'} {len(removed)} file(s)")
    for key in removed:
        print(" ", key)
