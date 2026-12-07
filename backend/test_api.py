"""Run: python -m unittest test_api (from backend/). Needs httpx for TestClient and
the local database (docker compose up -d)."""
import unittest
from pathlib import Path

import testenv  # noqa: F401  (must come before app)
from fastapi.testclient import TestClient

from app import auth, main, pipeline, scope, seed, store
from app.db import Session

SAMPLES = Path(__file__).parent / "samples"


class Workflow(unittest.TestCase):
    def setUp(self):
        seed.reset()
        self.c = TestClient(main.app)
        self.c.headers.update(self.token("admin@demo.org"))

    def token(self, email):
        res = self.c.post("/api/auth/login", json={"email": email, "password": auth.PASSWORD})
        return {"Authorization": f"Bearer {res.json()['token']}"}

    def decide(self, sid, stage, **body):
        return self.c.post(f"/api/submissions/{sid}/stages/{stage}/decision", json=body)

    def sub(self, sid):
        with Session() as session:
            rec = store.load(session, sid)
        return rec

    def state(self, sid):
        return self.sub(sid)["state"]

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

    def test_reviewer_portal_sees_only_own_assignments(self):
        self.decide("s2", "classification", action="approve", subdomains=["Entrepreneurship"])
        self.assertIn("r3", [r["id"] for r in self.sub("s2")["shortlist"]])
        self.decide("s2", "reviewers", action="approve", reviewerIds=["r3"])
        amara, sarah = self.token("reviewer2@demo.org"), self.token("reviewer@demo.org")
        mine = self.c.get("/api/reviewer/assignments", headers=amara).json()
        self.assertEqual([a["id"] for a in mine], ["s2"])
        self.assertEqual(mine[0]["status"], "invited")
        self.assertNotIn("authorId", mine[0])
        self.assertEqual(self.c.get("/api/reviewer/assignments", headers=sarah).json(), [])
        self.assertEqual(self.c.post("/api/reviewer/assignments/s2", json={"status": "accepted"}, headers=sarah).status_code, 404)
        self.assertEqual(self.c.get("/api/submissions", headers=amara).status_code, 403)
        url = "/api/reviewer/assignments/s2"
        self.assertEqual(self.c.post(url, json={"status": "accepted"}, headers=amara).json()["status"], "accepted")
        # Completing needs a report now; the bare status is refused.
        self.assertEqual(self.c.post(url, json={"status": "completed"}, headers=amara).status_code, 422)
        self.assertEqual(self.report("s2", amara).status_code, 200)
        self.assertEqual(self.state("s2"), "AWAITING_DECISION")

    def report(self, sid, who, **body):
        body = {"recommendation": "minor_revision", "commentsToAuthor": "Clarify the sample.",
                "commentsToEditor": "Promising; check the measures.", **body}
        return self.c.post(f"/api/reviewer/assignments/{sid}/report", json=body, headers=who)

    def in_review_with_amara(self, sid="s2"):
        self.decide(sid, "classification", action="approve", subdomains=["Entrepreneurship"])
        self.decide(sid, "reviewers", action="approve", reviewerIds=["r3"])
        return self.token("reviewer2@demo.org")

    def test_report_is_written_once_and_shown_by_role(self):
        amara = self.in_review_with_amara()
        url = "/api/reviewer/assignments/s2"
        self.assertEqual(self.report("s2", amara).status_code, 409)  # not accepted yet
        self.c.post(url, json={"status": "accepted"}, headers=amara)
        self.assertEqual(self.report("s2", amara, commentsToAuthor="  ").status_code, 422)
        self.assertEqual(self.report("s2", amara, recommendation="maybe").status_code, 422)
        mine = self.report("s2", amara).json()
        self.assertEqual((mine["status"], mine["report"]["recommendation"]), ("completed", "minor_revision"))
        self.assertEqual(self.report("s2", amara, recommendation="reject").status_code, 409)

        editor_view = self.c.get("/api/submissions/s2").json()
        report = editor_view["assignments"][0]["report"]
        self.assertEqual(report["commentsToEditor"], "Promising; check the measures.")
        self.assertIn("recommends minor revision", [a["detail"] for a in editor_view["audit"]])

        author = self.token("mei.lin@nus.edu.sg")
        self.assertEqual(self.c.get("/api/submissions/s2", headers=author).json()["reviews"], [])
        self.c.post("/api/submissions/s2/final-decision", json={"decision": "revise", "reason": "Minor issues"})
        seen = self.c.get("/api/submissions/s2", headers=author).json()
        self.assertEqual((seen["decision"], seen["reviews"]), ("revise", [{"commentsToAuthor": "Clarify the sample."}]))
        self.assertNotIn("Promising", str(seen))

    def test_reviewer_gets_the_pdf_only_after_accepting(self):
        res = self.upload("01_amj_fit_empirical")
        self.assertEqual(res.status_code, 201)
        sid = res.json()["id"]
        self.assertEqual(self.state(sid), "SHORTLIST_PENDING")
        self.decide(sid, "reviewers", action="approve", reviewerIds=["r3"])
        amara, sarah = self.token("reviewer2@demo.org"), self.token("reviewer@demo.org")
        url = f"/api/reviewer/assignments/{sid}"
        view = self.c.get("/api/reviewer/assignments", headers=amara).json()[0]
        self.assertTrue(view["hasPdf"])
        self.assertNotIn("fileName", view)
        self.assertEqual(self.c.get(url + "/manuscript", headers=amara).status_code, 403)
        self.assertEqual(self.c.get(url + "/manuscript", headers=sarah).status_code, 404)
        self.c.post(url, json={"status": "accepted"}, headers=amara)
        pdf = self.c.get(url + "/manuscript", headers=amara)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertEqual(pdf.headers["content-disposition"], f'attachment; filename="manuscript-{sid}-v1.pdf"')
        self.assertEqual(self.c.get(f"/api/submissions/{sid}/manuscript").content, pdf.content)
        self.assertEqual(self.c.get(f"/api/submissions/{sid}/manuscript",
                                    headers=self.token("mei.lin@nus.edu.sg")).status_code, 404)

    def test_demo_papers_have_no_pdf(self):
        amara = self.in_review_with_amara()
        self.c.post("/api/reviewer/assignments/s2", json={"status": "accepted"}, headers=amara)
        self.assertFalse(self.c.get("/api/reviewer/assignments", headers=amara).json()[0]["hasPdf"])
        self.assertEqual(self.c.get("/api/reviewer/assignments/s2/manuscript", headers=amara).status_code, 404)

    def test_workload_follows_accepted_reviews(self):
        def load():
            return next(r[4] for r in self.sub("s2").pool if r[0] == "r3")
        start = load()
        amara = self.in_review_with_amara()
        self.assertEqual(load(), start)  # an invitation is not yet work
        self.c.post("/api/reviewer/assignments/s2", json={"status": "accepted"}, headers=amara)
        self.assertEqual(load(), start + 1)
        self.report("s2", amara)
        self.assertEqual(load(), start)

    def test_labels_then_full_review(self):
        self.decide("s2", "classification", action="approve", subdomains=["Entrepreneurship"])
        self.assertEqual(self.state("s2"), "SHORTLIST_PENDING")
        before = len(self.sub("s2")["audit"])
        self.assertEqual(self.decide("s2", "reviewers", action="approve", reviewerIds=["nobody"]).status_code, 422)
        self.assertEqual(len(self.sub("s2")["audit"]), before)
        ids = [r["id"] for r in self.sub("s2")["shortlist"]][:3]
        self.decide("s2", "reviewers", action="approve", reviewerIds=ids)
        url = "/api/submissions/s2/assignments/"
        self.c.post(url + ids[0], json={"status": "declined"})
        self.assertEqual(len(self.sub("s2")["assignments"]), 3)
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
        ids = [r["id"] for r in self.sub("s1")["shortlist"]][:2]
        self.decide("s1", "reviewers", action="approve", reviewerIds=ids)
        for rid in ids:
            self.c.post(f"/api/submissions/s1/assignments/{rid}", json={"status": "declined"})
        self.assertEqual(self.state("s1"), "SHORTLIST_PENDING")
        again = [r["id"] for r in self.sub("s1")["shortlist"]]
        self.assertFalse(set(ids) & set(again))
        self.decide("s1", "reviewers", action="approve", reviewerIds=again[:1])
        self.assertEqual(self.state("s1"), "IN_REVIEW")

    def test_conflict_check_ignores_case_and_spacing(self):
        sub = self.sub("s1")
        sub["institution"] = "  wharton SCHOOL "
        pipeline.run_reviewers(sub)
        self.assertNotIn("r1", [r["id"] for r in sub["shortlist"]])

    def test_fields_for_another_stage_are_refused(self):
        res = self.decide("s3", "scope", action="approve", reason="x", reviewerIds=["r1"])
        self.assertEqual(res.status_code, 422)

    def upload(self, name, content=None):
        parts = (SAMPLES / f"{name}.txt").read_text().split("\n")
        form = {"title": parts[1], "abstract": parts[4]}
        data = content if content is not None else (SAMPLES / f"{name}.pdf").read_bytes()
        return self.c.post("/api/submissions", headers=self.token("author@demo.org"), data=form, files={"file": ("a.pdf", data)})

    def test_upload_rejects_unreadable_files(self):
        for bad in (b"nope", b"%PDF-1.7"):
            self.assertEqual(self.upload("01_amj_fit_empirical", bad).status_code, 422)

    def test_scope_on_sample_papers(self):
        expected = {"01_amj_fit_empirical": False, "02_conceptual_management": True,
                    "03_off_topic_empirical": True}
        for name, flagged in expected.items():
            sid = self.upload(name).json()["id"]
            self.assertEqual(self.sub(sid)["runs"][0]["flagged"], flagged, self.sub(sid)["runs"][0]["evidence"])

    def test_pasted_abstract_cannot_vouch_for_another_pdf(self):
        title, abstract = "Employee voice in teams", "Managers and employees in firms."
        body = scope.extract_text((SAMPLES / "03_off_topic_empirical.pdf").read_bytes())
        self.assertTrue(scope.assess(title, abstract, body)["flagged"])

    def test_education_paper_is_flagged(self):
        body = scope.extract_text((SAMPLES / "01_amj_fit_empirical.pdf").read_bytes())
        self.assertTrue(scope.assess("Teaching leadership in the classroom", "", body)["flagged"])


    def test_specter_ranks_fit_above_off_topic(self):
        def score(name):
            body = scope.extract_text((SAMPLES / f"{name}.pdf").read_bytes())
            return scope.topical_fit("", "", " ".join(body.split()[:400]))["score"]
        try:
            fit, off = score("01_amj_fit_empirical"), score("03_off_topic_empirical")
        except scope.embeddings.Unavailable:
            self.skipTest("SPECTER2 not available")
        self.assertGreater(fit, off)

    def test_keyword_fallback_when_model_missing(self):
        def broken(*a, **k):
            raise scope.embeddings.Unavailable("offline")
        original = scope.topical_fit
        scope.topical_fit = broken
        try:
            body = scope.extract_text((SAMPLES / "01_amj_fit_empirical.pdf").read_bytes())
            r = scope.assess("", "", body)
        finally:
            scope.topical_fit = original
        self.assertFalse(r["flagged"], r["evidence"])
        self.assertEqual(r["model"], scope.RULES_VERSION)
        self.assertIn("keyword fallback", r["evidence"][0])


if __name__ == "__main__":
    unittest.main()
