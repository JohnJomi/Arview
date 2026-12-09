"""Real accounts: password hashing, sign-in throttling, self-registration, invitations, deactivation."""
import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone

import testenv  # noqa: F401  (before anything from app)
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app import auth, main, seed, store
from app.db import Session
from app.models import AuthToken, Reviewer, User

GOOD = "a-long-enough-passphrase"
EMAIL_AS_PW = "ana@uni.edu"  # a test input: a password equal to the account's own email must be refused
HERE = os.path.dirname(os.path.abspath(__file__))


class Base(unittest.TestCase):
    def setUp(self):
        seed.reset()
        auth.login_failures.reset()
        auth.registrations.reset()
        self.c = TestClient(main.app)

    def login(self, email, password=None, client=None):
        return (client or self.c).post("/api/auth/login", json={"email": email, "password": password or auth.PASSWORD})

    def headers(self, email="admin@demo.org", password=None):
        return {"Authorization": f"Bearer {self.login(email, password).json()['token']}"}

    def user(self, email):
        with Session() as session:
            return session.scalar(select(User).where(User.email == email))

    def invite(self, **over):
        body = {"name": "Nia Obi", "email": "nia@uni.edu", "institution": "Uni", "role": "reviewer",
                "domains": ["Strategy"], **over}
        return self.c.post("/api/admin/users", json=body, headers=self.headers())

    def token_of(self, link):
        return link.split("token=")[1]


class Passwords(unittest.TestCase):
    def test_a_hash_verifies_only_the_right_password(self):
        stored = auth.hash_password(GOOD)
        self.assertTrue(auth.verify_password(GOOD, stored))
        self.assertFalse(auth.verify_password(GOOD + "x", stored))
        self.assertNotIn(GOOD, stored)
        self.assertNotEqual(stored, auth.hash_password(GOOD))  # a fresh salt each time

    def test_no_hash_or_a_damaged_one_never_verifies(self):
        for stored in (None, "", "garbage", "scrypt$1$2", "md5$16384$8$1$AAAA$AAAA"):
            self.assertFalse(auth.verify_password(GOOD, stored), stored)

    def test_the_password_rules(self):
        from fastapi import HTTPException
        for bad in ("short", "x" * 129, "has\x00nul-char-1234", "me@uni.edu"):
            with self.assertRaises(HTTPException, msg=bad):
                auth.check_new_password(bad, "me@uni.edu")
        auth.check_new_password(GOOD, "me@uni.edu")


class SignIn(Base):
    def test_each_user_has_their_own_hash_and_the_demo_password_works(self):
        self.assertEqual(self.login("author@demo.org").status_code, 200)
        self.assertEqual(self.login("author@demo.org", "wrong-password").status_code, 401)
        self.assertTrue(self.user("author@demo.org").password_hash.startswith("scrypt$"))

    def test_an_unknown_email_and_a_wrong_password_look_the_same(self):
        a = self.login("nobody@demo.org", "wrong-password-1")
        b = self.login("author@demo.org", "wrong-password-1")
        self.assertEqual((a.status_code, a.json()), (b.status_code, b.json()))

    def test_an_invited_user_without_a_password_cannot_sign_in(self):
        self.invite()
        self.assertEqual(self.login("nia@uni.edu", "").status_code, 401)
        self.assertEqual(self.login("nia@uni.edu", GOOD).status_code, 401)

    def test_five_wrong_passwords_lock_the_account_even_for_the_right_one(self):
        for _ in range(auth.MAX_FAILURES):
            self.assertEqual(self.login("author@demo.org", "wrong-password-1").status_code, 401)
        locked = self.login("author@demo.org")
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(self.login("reviewer@demo.org").status_code, 200)  # another account is unaffected
        with Session() as session:  # the lock ends by itself
            user = session.scalar(select(User).where(User.email == "author@demo.org"))
            user.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
            session.commit()
        self.assertEqual(self.login("author@demo.org").status_code, 200)

    def test_a_good_sign_in_clears_the_count(self):
        for _ in range(auth.MAX_FAILURES - 1):
            self.login("author@demo.org", "wrong-password-1")
        self.assertEqual(self.login("author@demo.org").status_code, 200)
        self.assertEqual(self.user("author@demo.org").failed_logins, 0)
        for _ in range(auth.MAX_FAILURES - 1):  # not locked: the earlier failures no longer count
            self.assertEqual(self.login("author@demo.org", "wrong-password-1").status_code, 401)

    def test_one_address_that_keeps_failing_is_refused(self):
        for i in range(auth.IP_FAILURES):
            self.login(f"nobody{i}@demo.org", "wrong-password-1")  # different emails: no account locks
        self.assertEqual(self.login("author@demo.org").status_code, 429)
        auth.login_failures.reset()
        self.assertEqual(self.login("author@demo.org").status_code, 200)

    def test_a_deactivated_account_cannot_sign_in_or_keep_a_session(self):
        admin, token = self.headers(), self.headers("author@demo.org")
        uid = self.user("author@demo.org").id
        self.assertEqual(self.c.get("/api/submissions", headers=token).status_code, 200)
        self.assertEqual(self.c.post(f"/api/admin/users/{uid}/deactivate", headers=admin).status_code, 200)
        self.assertEqual(self.c.get("/api/submissions", headers=token).status_code, 401)
        self.assertEqual(self.login("author@demo.org").status_code, 403)
        self.assertEqual(self.login("author@demo.org", "wrong-password-1").status_code, 401)  # no hint without the password
        self.assertEqual(self.c.post(f"/api/admin/users/{uid}/reactivate", headers=admin).status_code, 200)
        self.assertEqual(self.login("author@demo.org").status_code, 200)

    def test_a_tampered_or_expired_token_is_refused(self):
        token = self.login("author@demo.org").json()["token"]
        uid, exp, stamp, sig = token.split(".")
        for bad in (f"{uid}.{int(exp) + 99}.{stamp}.{sig}", f"u6.{exp}.{stamp}.{sig}", token[:-2] + "00", "", "x.y"):
            res = self.c.get("/api/submissions", headers={"Authorization": f"Bearer {bad}"})
            self.assertEqual(res.status_code, 401, bad)
        expired = f"{uid}.{int(exp) - auth.TTL - 5}.{stamp}"
        res = self.c.get("/api/submissions", headers={"Authorization": f"Bearer {expired}.{auth._sign(expired)}"})
        self.assertEqual(res.status_code, 401)


class ChangePassword(Base):
    def test_changing_it_ends_the_other_sessions_and_keeps_this_one(self):
        old = self.headers("author@demo.org")
        res = self.c.post("/api/auth/password", json={"current": auth.PASSWORD, "new": GOOD}, headers=old)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.c.get("/api/submissions", headers=old).status_code, 401)
        fresh = {"Authorization": f"Bearer {res.json()['token']}"}
        self.assertEqual(self.c.get("/api/submissions", headers=fresh).status_code, 200)
        self.assertEqual(self.login("author@demo.org").status_code, 401)
        self.assertEqual(self.login("author@demo.org", GOOD).status_code, 200)

    def test_the_current_password_and_the_rules_are_required(self):
        h = self.headers("author@demo.org")
        self.assertEqual(self.c.post("/api/auth/password", json={"current": "nope-nope-nope", "new": GOOD}, headers=h).status_code, 403)
        self.assertEqual(self.c.post("/api/auth/password", json={"current": auth.PASSWORD, "new": "short"}, headers=h).status_code, 422)
        self.assertEqual(self.c.post("/api/auth/password", json={"current": auth.PASSWORD, "new": GOOD}).status_code, 401)


class Register(Base):
    body = {"name": "Ana Lima", "email": "  Ana@Uni.EDU ", "institution": "Uni", "password": GOOD}

    def test_an_author_registers_and_is_signed_in(self):
        res = self.c.post("/api/auth/register", json=self.body)
        self.assertEqual(res.status_code, 201)
        self.assertEqual((res.json()["user"]["role"], res.json()["user"]["email"]), ("author", "ana@uni.edu"))
        headers = {"Authorization": f"Bearer {res.json()['token']}"}
        self.assertEqual(self.c.get("/api/submissions", headers=headers).json(), [])
        self.assertEqual(self.login("ana@uni.edu", GOOD).status_code, 200)

    def test_nobody_can_register_as_a_reviewer_or_admin(self):
        res = self.c.post("/api/auth/register", json={**self.body, "role": "admin", "reviewerId": "r1"})
        self.assertEqual(self.user("ana@uni.edu").role, "author")
        self.assertEqual(res.json()["user"]["role"], "author")

    def test_bad_input_is_refused_and_creates_nothing(self):
        for over in ({"password": "short"}, {"email": "not-an-email"}, {"name": "  "}, {"institution": ""},
                     {"password": EMAIL_AS_PW}, {"email": "x" * 400 + "@u.edu"}):
            res = self.c.post("/api/auth/register", json={**self.body, **over})
            self.assertIn(res.status_code, (422,), over)
        self.assertIsNone(self.user("ana@uni.edu"))

    def test_an_email_can_be_registered_once(self):
        self.assertEqual(self.c.post("/api/auth/register", json=self.body).status_code, 201)
        self.assertEqual(self.c.post("/api/auth/register", json={**self.body, "email": "ANA@uni.edu"}).status_code, 409)
        self.assertEqual(self.c.post("/api/auth/register", json={**self.body, "email": "admin@demo.org"}).status_code, 409)

    def test_registrations_from_one_address_are_limited(self):
        for i in range(10):
            self.assertEqual(self.c.post("/api/auth/register", json={**self.body, "email": f"a{i}@uni.edu"}).status_code, 201)
        self.assertEqual(self.c.post("/api/auth/register", json={**self.body, "email": "late@uni.edu"}).status_code, 429)


class Invitations(Base):
    def test_only_an_admin_can_invite_list_or_deactivate(self):
        author = self.headers("author@demo.org")
        body = {"name": "X Y", "email": "x@y.edu", "institution": "Y", "role": "admin"}
        self.assertEqual(self.c.post("/api/admin/users", json=body, headers=author).status_code, 403)
        self.assertEqual(self.c.post("/api/admin/users", json=body).status_code, 401)
        self.assertEqual(self.c.get("/api/admin/users", headers=author).status_code, 403)
        uid = self.user("reviewer@demo.org").id
        for action in ("deactivate", "reactivate", "link"):
            self.assertEqual(self.c.post(f"/api/admin/users/{uid}/{action}", headers=author).status_code, 403, action)

    def test_an_invited_reviewer_sets_a_password_through_the_link_once(self):
        res = self.invite()
        self.assertEqual(res.status_code, 201)
        token = self.token_of(res.json()["link"])
        with Session() as session:  # the link is kept only as a hash
            stored = session.scalar(select(AuthToken.token_hash))
            self.assertEqual((len(stored), stored == token), (64, False))
            reviewer = session.scalar(select(Reviewer).where(Reviewer.name == "Nia Obi"))
            self.assertEqual((reviewer.domains, reviewer.workload, reviewer.cap), (["Strategy"], 0, 4))
        done = self.c.post("/api/auth/set-password", json={"token": token, "password": GOOD})
        self.assertEqual(done.status_code, 200)
        self.assertEqual((done.json()["user"]["role"], bool(done.json()["user"]["reviewerId"])), ("reviewer", True))
        self.assertEqual(self.login("nia@uni.edu", GOOD).status_code, 200)
        again = self.c.post("/api/auth/set-password", json={"token": token, "password": GOOD + "2"})
        self.assertEqual(again.status_code, 400)  # one use only
        self.assertEqual(self.login("nia@uni.edu", GOOD + "2").status_code, 401)

    def test_a_link_expires_and_a_new_one_replaces_the_old(self):
        first = self.token_of(self.invite().json()["link"])
        uid = self.user("nia@uni.edu").id
        second = self.token_of(self.c.post(f"/api/admin/users/{uid}/link", headers=self.headers()).json()["link"])
        self.assertEqual(self.c.post("/api/auth/set-password", json={"token": first, "password": GOOD}).status_code, 400)
        with Session() as session:
            row = session.scalars(select(AuthToken).where(AuthToken.used_at.is_(None))).one()
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            session.commit()
        self.assertEqual(self.c.post("/api/auth/set-password", json={"token": second, "password": GOOD}).status_code, 400)
        self.assertEqual(self.c.post("/api/auth/set-password", json={"token": "made-up", "password": GOOD}).status_code, 400)

    def test_a_weak_password_does_not_use_up_the_link(self):
        token = self.token_of(self.invite().json()["link"])
        self.assertEqual(self.c.post("/api/auth/set-password", json={"token": token, "password": "short"}).status_code, 422)
        self.assertEqual(self.c.post("/api/auth/set-password", json={"token": token, "password": GOOD}).status_code, 200)

    def test_a_link_resets_a_forgotten_password_and_ends_old_sessions(self):
        uid = self.user("author@demo.org").id
        old = self.headers("author@demo.org")
        link = self.c.post(f"/api/admin/users/{uid}/link", headers=self.headers()).json()["link"]
        self.assertEqual(self.c.post("/api/auth/set-password", json={"token": self.token_of(link), "password": GOOD}).status_code, 200)
        self.assertEqual(self.c.get("/api/submissions", headers=old).status_code, 401)
        self.assertEqual(self.login("author@demo.org").status_code, 401)  # the old password no longer works
        self.assertEqual(self.login("author@demo.org", GOOD).status_code, 200)

    def test_a_deactivated_account_gets_no_link_and_cannot_redeem_one(self):
        token = self.token_of(self.invite().json()["link"])
        uid = self.user("nia@uni.edu").id
        admin = self.headers()
        self.c.post(f"/api/admin/users/{uid}/deactivate", headers=admin)
        self.assertEqual(self.c.post(f"/api/admin/users/{uid}/link", headers=admin).status_code, 409)
        self.assertEqual(self.c.post("/api/auth/set-password", json={"token": token, "password": GOOD}).status_code, 403)

    def test_invitation_input_is_checked(self):
        for over in ({"email": "nope"}, {"name": " "}, {"institution": ""}, {"role": "superuser"}, {"domains": []},
                     {"cap": 0}, {"cap": 99}):
            self.assertEqual(self.invite(**over).status_code, 422, over)
        self.assertEqual(self.invite(role="author", domains=[]).status_code, 201)  # only reviewers need expertise
        self.assertEqual(self.invite(email="NIA@uni.edu").status_code, 409)
        self.assertEqual(self.invite(email="admin@demo.org").status_code, 409)

    def test_an_invited_admin_is_an_admin(self):
        token = self.token_of(self.invite(role="admin", domains=[]).json()["link"])
        res = self.c.post("/api/auth/set-password", json={"token": token, "password": GOOD}).json()
        headers = {"Authorization": f"Bearer {res['token']}"}
        self.assertEqual(self.c.get("/api/admin/users", headers=headers).status_code, 200)


class Directory(Base):
    def test_the_list_shows_status_and_never_a_hash(self):
        self.invite()
        res = self.c.get("/api/admin/users", headers=self.headers())
        self.assertEqual(res.status_code, 200)
        rows = {u["email"]: u for u in res.json()}
        self.assertEqual(len(rows), 8)
        self.assertTrue(rows["nia@uni.edu"]["pending"])
        self.assertFalse(rows["author@demo.org"]["pending"])
        self.assertTrue(rows["author@demo.org"]["active"])
        self.assertEqual(rows["author@demo.org"]["submissions"], 1)
        self.assertNotIn("scrypt", res.text)
        self.assertNotIn("password", json.dumps([k for u in res.json() for k in u]).lower())

    def test_an_admin_cannot_deactivate_themselves(self):
        me = self.user("admin@demo.org").id
        self.assertEqual(self.c.post(f"/api/admin/users/{me}/deactivate", headers=self.headers()).status_code, 409)
        self.assertEqual(self.c.get("/api/admin/users", headers=self.headers()).status_code, 200)

    def test_an_unknown_user_is_not_found(self):
        for action in ("deactivate", "reactivate", "link"):
            self.assertEqual(self.c.post(f"/api/admin/users/nope/{action}", headers=self.headers()).status_code, 404)

    def test_a_deactivated_reviewer_is_no_longer_offered_papers(self):
        with Session() as session:
            before = {row[0] for row in store.reviewer_pool(session)}
        self.assertIn("r1", before)
        uid = self.user("reviewer@demo.org").id  # Sarah Whitfield, r1
        self.c.post(f"/api/admin/users/{uid}/deactivate", headers=self.headers())
        with Session() as session:
            after = {row[0] for row in store.reviewer_pool(session)}
        self.assertEqual(before - after, {"r1"})
        self.c.post(f"/api/admin/users/{uid}/reactivate", headers=self.headers())
        with Session() as session:
            self.assertIn("r1", {row[0] for row in store.reviewer_pool(session)})

    def test_the_editor_sees_the_real_author_name_on_each_paper(self):
        admin = self.headers()
        papers = self.c.get("/api/submissions", headers=admin).json()
        self.assertEqual({p["id"]: p["authorName"] for p in papers}["s2"], "Mei Lin")
        self.assertEqual(self.c.get("/api/submissions/s2", headers=admin).json()["authorName"], "Mei Lin")
        mine = self.c.get("/api/submissions", headers=self.headers("author@demo.org")).json()
        self.assertNotIn("authorName", mine[0])  # authors get their own shape, unchanged


class Settings(unittest.TestCase):
    def run_config(self, **env):
        full = {k: v for k, v in os.environ.items() if k not in ("AUTH_SECRET", "APP_ENV")}
        full.update(env)
        return subprocess.run([sys.executable, "-c", "from app import auth"], env=full, capture_output=True,
                              text=True, cwd=HERE)

    def test_production_needs_a_long_secret(self):
        base = {"APP_ENV": "production", "DATABASE_URL": os.environ["DATABASE_URL"]}
        for secret in ("", "short"):
            out = self.run_config(**base, AUTH_SECRET=secret)
            self.assertNotEqual(out.returncode, 0)
            self.assertIn("AUTH_SECRET", out.stderr)
        self.assertEqual(self.run_config(**base, AUTH_SECRET="s" * 40).returncode, 0)

    def test_production_does_not_print_a_demo_password(self):
        out = self.run_config(APP_ENV="production", DATABASE_URL=os.environ["DATABASE_URL"], AUTH_SECRET="s" * 40)
        self.assertNotIn("DEMO_PASSWORD", out.stderr + out.stdout)


class Schema(unittest.TestCase):
    def test_the_migration_round_trips(self):
        from alembic import command
        from alembic.config import Config
        from app.db import engine
        seed.reset()
        cfg = Config(os.path.join(HERE, "alembic.ini"))
        command.downgrade(cfg, "0003")
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            cols = {r[0] for r in conn.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'"))}
        self.assertTrue({"password_hash", "active", "failed_logins", "locked_until"} <= cols)


if __name__ == "__main__":
    unittest.main()
