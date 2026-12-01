"""Run: python -m unittest test_api (from backend/). Needs httpx for TestClient."""
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app import main, scope, seed

SAMPLES = Path(__file__).parent / "samples"


class Workflow(unittest.TestCase):
    def setUp(self):
        main.db.clear()
        main.db.update(seed.build())
        self.c = TestClient(main.app)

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

    def test_author_view_hides_reviewers(self):
        for s in self.c.get("/api/submissions?authorId=u2").json():
            self.assertEqual((s["shortlist"], s["audit"]), ([], []))

    def upload(self, name, content=None):
        parts = (SAMPLES / f"{name}.txt").read_text().split("\n")
        form = {"authorId": "u1", "title": parts[1], "abstract": parts[4]}
        data = content if content is not None else (SAMPLES / f"{name}.pdf").read_bytes()
        return self.c.post("/api/submissions", data=form, files={"file": ("a.pdf", data)})

    def test_upload_rejects_unreadable_files(self):
        for bad in (b"nope", b"%PDF-1.7"):
            self.assertEqual(self.upload("01_amj_fit_empirical", bad).status_code, 422)

    def test_scope_on_sample_papers(self):
        expected = {"01_amj_fit_empirical": False, "02_conceptual_management": True,
                    "03_off_topic_empirical": True}
        for name, flagged in expected.items():
            sid = self.upload(name).json()["id"]
            self.assertEqual(main.db[sid]["runs"][0]["flagged"], flagged, main.db[sid]["runs"][0]["evidence"])

    def test_pasted_abstract_cannot_vouch_for_another_pdf(self):
        title, abstract = "Employee voice in teams", "Managers and employees in firms."
        body = scope.extract_text((SAMPLES / "03_off_topic_empirical.pdf").read_bytes())
        self.assertTrue(scope.assess(title, abstract, body)["flagged"])

    def test_education_paper_is_flagged(self):
        body = scope.extract_text((SAMPLES / "01_amj_fit_empirical.pdf").read_bytes())
        self.assertTrue(scope.assess("Teaching leadership in the classroom", "", body)["flagged"])


if __name__ == "__main__":
    unittest.main()
