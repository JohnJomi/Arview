"""Run: python -m unittest test_api (from backend/). Needs httpx for TestClient."""
import unittest

from fastapi.testclient import TestClient

from app import auth, main, pipeline, seed


class Workflow(unittest.TestCase):
    def setUp(self):
        main.db.clear()
        main.db.update(seed.build())
        self.c = TestClient(main.app)
        self.c.headers.update(self.token("admin@demo.org"))

    def token(self, email):
        res = self.c.post("/api/auth/login", json={"email": email, "password": auth.PASSWORD})
        return {"Authorization": f"Bearer {res.json()['token']}"}

    def decide(self, sid, stage, **body):
        return self.c.post(f"/api/submissions/{sid}/stages/{stage}/decision", json=body)

    def state(self, sid):
        return main.db[sid]["state"]

    def test_seed_covers_every_gate(self):
        self.assertEqual([self.state(s) for s in ("s1", "s2", "s3", "s4")],
                         ["SHORTLIST_PENDING", "CLASSIFICATION_REVIEW", "SCOPE_FLAGGED", "PLAGIARISM_FLAGGED"])

    def test_flag_confirm_and_override(self):
        self.assertEqual(self.decide("s3", "scope", action="override").status_code, 422)
        self.assertEqual(self.decide("s3", "scope", action="approve", reason="conceptual").status_code, 200)
        self.assertEqual(self.state("s3"), "DESK_REJECTED")
        self.decide("s4", "plagiarism", action="override", reason="own prior work")
        self.assertEqual(self.state("s4"), "SHORTLIST_PENDING")

    def test_wrong_stage_is_refused(self):
        self.assertEqual(self.decide("s3", "plagiarism", action="override", reason="x").status_code, 409)

    def test_labels_then_full_review(self):
        self.decide("s2", "classification", action="approve", subdomains=["Entrepreneurship"])
        self.assertEqual(self.state("s2"), "SHORTLIST_PENDING")
        before = len(main.db["s2"]["audit"])
        self.assertEqual(self.decide("s2", "reviewers", action="approve", reviewerIds=["nobody"]).status_code, 422)
        self.assertEqual(len(main.db["s2"]["audit"]), before)
        ids = [r["id"] for r in main.db["s2"]["shortlist"]][:3]
        self.decide("s2", "reviewers", action="approve", reviewerIds=ids)
        url = "/api/submissions/s2/assignments/"
        self.c.post(url + ids[0], json={"status": "declined"})
        self.assertEqual(len(main.db["s2"]["assignments"]), 3)
        for rid in ids[1:]:
            self.c.post(url + rid, json={"status": "accepted"})
            self.c.post(url + rid, json={"status": "completed"})
        self.assertEqual(self.state("s2"), "AWAITING_DECISION")
        self.c.post("/api/submissions/s2/final-decision", json={"decision": "revise", "reason": "r"})
        self.assertEqual(self.state("s2"), "DECIDED")

    def test_requires_sign_in(self):
        self.c.headers.pop("Authorization")
        self.assertEqual(self.c.get("/api/submissions").status_code, 401)
        self.assertEqual(self.c.get("/api/submissions/s1", headers={"Authorization": "Bearer u6.9999999999.x"}).status_code, 401)
        self.assertEqual(self.decide("s3", "scope", action="approve", reason="x").status_code, 401)

    def test_author_sees_only_their_own_without_reviewers(self):
        as_author = self.token("mei.lin@nus.edu.sg")
        subs = self.c.get("/api/submissions", headers=as_author).json()
        self.assertEqual([(s["id"], s["shortlist"], s["audit"]) for s in subs], [("s2", [], [])])
        self.assertEqual(self.c.get("/api/submissions/s1", headers=as_author).status_code, 404)
        res = self.c.post("/api/submissions/s2/final-decision", headers=as_author,
                          json={"decision": "accept", "reason": "x"})
        self.assertEqual(res.status_code, 403)

    def test_all_declined_returns_to_editor(self):
        ids = [r["id"] for r in main.db["s1"]["shortlist"]][:2]
        self.decide("s1", "reviewers", action="approve", reviewerIds=ids)
        for rid in ids:
            self.c.post(f"/api/submissions/s1/assignments/{rid}", json={"status": "declined"})
        self.assertEqual(self.state("s1"), "SHORTLIST_PENDING")
        again = [r["id"] for r in main.db["s1"]["shortlist"]]
        self.assertFalse(set(ids) & set(again))
        self.decide("s1", "reviewers", action="approve", reviewerIds=again[:1])
        self.assertEqual(self.state("s1"), "IN_REVIEW")

    def test_conflict_check_ignores_case_and_spacing(self):
        sub = {**main.db["s1"], "institution": "  wharton SCHOOL ", "runs": [], "audit": []}
        pipeline.run_reviewers(sub)
        self.assertNotIn("r1", [r["id"] for r in sub["shortlist"]])

    def test_fields_for_another_stage_are_refused(self):
        res = self.decide("s3", "scope", action="approve", reason="x", reviewerIds=["r1"])
        self.assertEqual(res.status_code, 422)

    def test_upload(self):
        as_author = self.token("author@demo.org")
        form = {"title": "A field study", "abstract": "Survey data."}
        bad = self.c.post("/api/submissions", headers=as_author, data=form, files={"file": ("a.pdf", b"nope")})
        self.assertEqual(bad.status_code, 422)
        ok = self.c.post("/api/submissions", headers=as_author, data=form, files={"file": ("a.pdf", b"%PDF-1.7")})
        self.assertEqual((ok.json()["state"], ok.json()["authorId"]), ("SHORTLIST_PENDING", "u1"))


if __name__ == "__main__":
    unittest.main()
