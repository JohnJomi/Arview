"""What the database and file storage must guarantee. Run like test_api."""
import hashlib
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import testenv  # noqa: F401  (must come before app)
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app import auth, cleanup, config, main, seed, store
from app.storage import LocalStorage
from app.db import Session, engine
from alembic import command
from alembic.config import Config
from app.models import ManuscriptFile, Reviewer, Submission

BACKEND = Path(__file__).parent
SAMPLE = (BACKEND / "samples" / "01_amj_fit_empirical.pdf").read_bytes()


class Persistence(unittest.TestCase):
    def setUp(self):
        seed.reset()
        self.c = TestClient(main.app)

    def token(self, email):
        res = self.c.post("/api/auth/login", json={"email": email, "password": auth.PASSWORD})
        return {"Authorization": f"Bearer {res.json()['token']}"}

    def upload(self, client=None):
        return (client or self.c).post(
            "/api/submissions", headers=self.token("author@demo.org"),
            data={"title": "Voice in teams", "abstract": "Managers and employees in firms."},
            files={"file": ("../../my paper.pdf", SAMPLE)})

    def stored(self):
        return sorted(p for p in Path(config.STORAGE_DIR).rglob("*") if p.is_file())

    def test_upload_saves_the_pdf_as_version_one(self):
        sid = self.upload().json()["id"]
        with Session() as session:
            row = session.scalars(select(ManuscriptFile).where(ManuscriptFile.submission_id == sid)).one()
            self.assertEqual((row.version, row.storage_key, row.size), (1, f"{sid}/v1.pdf", len(SAMPLE)))
            self.assertEqual(row.sha256, hashlib.sha256(SAMPLE).hexdigest())
        self.assertEqual((Path(config.STORAGE_DIR) / f"{sid}/v1.pdf").read_bytes(), SAMPLE)

    def test_failed_save_leaves_no_file_or_row(self):
        before = self.stored()
        client = TestClient(main.app, raise_server_exceptions=False)
        with mock.patch.object(store, "create", side_effect=RuntimeError("database down")):
            self.assertEqual(self.upload(client).status_code, 500)
        self.assertEqual(self.stored(), before)
        with Session() as session:
            self.assertEqual(len(session.scalars(select(Submission)).all()), 4)

    def test_an_unknown_commit_outcome_keeps_the_file(self):
        before = self.stored()
        client = TestClient(main.app, raise_server_exceptions=False)
        with mock.patch("sqlalchemy.orm.Session.commit", side_effect=RuntimeError("connection lost")):
            self.assertEqual(self.upload(client).status_code, 500)
        self.assertEqual(len(self.stored()), len(before) + 1)

    def test_cleanup_removes_only_unreferenced_old_files(self):
        sid = self.upload().json()["id"]
        kept = f"{sid}/v1.pdf"
        files = LocalStorage(config.STORAGE_DIR)
        files.save("s-orphan/v1.pdf", b"%PDF orphan")
        files.save("s-new/v1.pdf", b"%PDF still uploading")
        old = time.time() - 2 * cleanup.GRACE
        for key in (kept, "s-orphan/v1.pdf"):
            os.utime(Path(config.STORAGE_DIR) / key, (old, old))
        self.assertEqual(cleanup.sweep(files, dry_run=True), ["s-orphan/v1.pdf"])
        self.assertTrue((Path(config.STORAGE_DIR) / "s-orphan/v1.pdf").exists())
        self.assertEqual(cleanup.sweep(files), ["s-orphan/v1.pdf"])
        self.assertEqual(files.read(kept), SAMPLE)
        self.assertEqual(files.read("s-new/v1.pdf"), b"%PDF still uploading")
        files.delete("s-new/v1.pdf")

    def test_data_survives_a_restart(self):
        sid = self.upload().json()["id"]
        code = ("import sys; from app import store; from app.db import Session\n"
                "with Session() as s:\n"
                "    r = store.load(s, sys.argv[1]); print(r['title'], len(r['audit']), len(r.text) > 100)")
        out = subprocess.run([sys.executable, "-c", code, sid], cwd=BACKEND, env=os.environ,
                             capture_output=True, text=True, check=True).stdout
        self.assertIn("Voice in teams", out)
        self.assertTrue(out.strip().endswith("True"), out)

    def test_a_second_editor_waits_and_cannot_overwrite(self):
        headers = self.token("admin@demo.org")
        result = {}

        def second_editor():
            result["status"] = TestClient(main.app).post(
                "/api/submissions/s3/stages/scope/decision", headers=headers,
                json={"action": "override", "reason": "second"}).status_code

        with Session() as first:  # the first editor holds the paper while deciding
            sub = store.load(first, "s3", lock=True)
            thread = threading.Thread(target=second_editor)
            thread.start()
            thread.join(timeout=1.5)
            self.assertTrue(thread.is_alive(), "the second request should be waiting for the lock")
            sub["state"] = "DESK_REJECTED"
            store.save(first, sub)
            first.commit()
        thread.join(timeout=30)
        self.assertEqual(result.get("status"), 409)
        with Session() as session:
            self.assertEqual(store.load(session, "s3")["state"], "DESK_REJECTED")

    def test_audit_log_cannot_be_changed(self):
        for statement in ("UPDATE audit_events SET detail = 'x'", "DELETE FROM audit_events",
                          "TRUNCATE audit_events"):
            with self.assertRaisesRegex(DBAPIError, "append-only", msg=statement):
                with engine.begin() as conn:
                    conn.execute(text(statement))

    def test_reinviting_a_decliner_starts_a_new_invitation(self):
        admin = self.token("admin@demo.org")

        def post(path, **body):
            return self.c.post(f"/api/submissions/s1{path}", headers=admin, json=body)

        with Session() as session:
            first = store.load(session, "s1")["shortlist"][0]["id"]
        post("/stages/reviewers/decision", action="approve", reviewerIds=[first])
        post(f"/assignments/{first}", status="declined")  # nobody left: back to the editor
        with Session() as session:
            again = [r["id"] for r in store.load(session, "s1")["shortlist"]]
        if first not in again:  # decliners are offered again only when nobody else is eligible
            for rid in again:
                post("/stages/reviewers/decision", action="approve", reviewerIds=[rid])
                post(f"/assignments/{rid}", status="declined")
        self.assertEqual(post("/stages/reviewers/decision", action="approve", reviewerIds=[first]).status_code, 200)
        with Session() as session:
            row = next(a for a in store.load(session, "s1").row.assignments if a.reviewer_id == first)
            self.assertEqual((row.status, row.responded_at), ("invited", None))

    def test_demo_data_is_refused_in_production(self):
        with mock.patch.object(config, "APP_ENV", "production"):
            for action in (seed.load, seed.reset):
                with self.assertRaisesRegex(RuntimeError, "production"):
                    action()

    def test_migration_counts_reviews_accepted_before_it(self):
        """A review accepted under 0001 never added to workload; 0002 adds it so completion balances."""
        cfg = Config(BACKEND / "alembic.ini")
        admin = self.token("admin@demo.org")
        for body in ({"action": "approve", "subdomains": ["Entrepreneurship"]},
                     {"action": "approve", "reviewerIds": ["r3"]}):
            stage = "classification" if "subdomains" in body else "reviewers"
            self.c.post(f"/api/submissions/s2/stages/{stage}/decision", json=body, headers=admin)
        command.downgrade(cfg, "0001")
        with engine.begin() as conn:  # accepted the way 0001 did it: status only
            conn.execute(text("UPDATE assignments SET status = 'accepted' WHERE reviewer_id = 'r3'"))
            before = conn.scalar(text("SELECT workload FROM reviewers WHERE id = 'r3'"))
        command.upgrade(cfg, "head")
        with engine.begin() as conn:  # 0004 downgrade dropped the password column; give the demo users theirs again
            conn.execute(text("UPDATE users SET password_hash = :h"), {"h": auth.hash_password(auth.PASSWORD)})
        def workload():
            with Session() as session:
                return session.scalar(select(Reviewer.workload).where(Reviewer.id == "r3"))
        self.assertEqual(workload(), before + 1)
        amara = self.token("reviewer2@demo.org")
        res = self.c.post("/api/reviewer/assignments/s2/report", headers=amara,
                          json={"recommendation": "accept", "commentsToAuthor": "Fine."})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(workload(), before)

    def test_reset_refuses_a_real_database(self):
        with mock.patch.object(seed, "engine", mock.Mock(url=engine.url.set(database="arview"))):
            with self.assertRaisesRegex(RuntimeError, "Refusing"):
                seed.reset()


if __name__ == "__main__":
    unittest.main()
