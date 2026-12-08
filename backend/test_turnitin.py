"""Turnitin client and stage, against a fake server. Nothing here talks to Turnitin.

The fake follows the flow described in app/turnitin.py, so these tests prove OUR logic (ordering, never passing
an unchecked paper, no personal data sent, no secrets shown). They cannot prove Turnitin's real field names:
that needs the licence's reference and one run against the sandbox.
"""
import json
import unittest
from unittest import mock

import testenv  # noqa: F401  (before anything from app)
from app import config, pipeline, turnitin

PDF = b"%PDF-1.4 a manuscript"
KEY = "secret-key-123"


class FakeTCA:
    """Answers the routes the client uses. `sub_states` / `sim_states` are what each poll returns, in order."""

    def __init__(self, sub_states=("PROCESSING", "COMPLETE"), sim_states=("PROCESSING", {"status": "COMPLETE", "overall_match_percentage": 31}),
                 create_status=201, rate_limit_first=False):
        self.calls, self.sub_states, self.sim_states = [], list(sub_states), list(sim_states)
        self.create_status, self.rate_limit_first = create_status, rate_limit_first

    def __call__(self, method, url, headers, body):
        path = url.split("/api/v1", 1)[1]
        self.calls.append({"method": method, "path": path, "headers": headers, "body": body})
        if method == "POST" and path == "/submissions":
            if self.rate_limit_first:
                self.rate_limit_first = False
                return 429, {"Retry-After": "7"}, {}
            return self.create_status, {}, {"id": "sub1"} if self.create_status < 300 else {}
        if method == "PUT" and path.endswith("/original"):
            return 202, {}, {}
        if method == "GET" and path == "/submissions/sub1":
            state = self.sub_states.pop(0) if len(self.sub_states) > 1 else self.sub_states[0]
            return 200, {}, state if isinstance(state, dict) else {"status": state}
        if method == "PUT" and path.endswith("/similarity"):
            return 202, {}, {}
        if method == "GET" and path.endswith("/similarity"):
            state = self.sim_states.pop(0) if len(self.sim_states) > 1 else self.sim_states[0]
            return 200, {}, state if isinstance(state, dict) else {"status": state}
        return 404, {}, {}


class Clock:
    """Time moves only when the client sleeps, so timeouts need no real waiting."""

    def __init__(self):
        self.now, self.slept = 0.0, []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def __call__(self):
        return self.now


def client(fake, clock=None, **kw):
    clock = clock or Clock()
    return turnitin.Client("https://tenant.turnitin.com/api/v1", KEY, integration_name="Arview", integration_version="1.0",
                           eula_version="v1beta", transport=fake, sleep=clock.sleep, clock=clock,
                           timeout_s=kw.get("timeout_s", 60), poll_s=3)


class ClientFlow(unittest.TestCase):
    def test_a_check_goes_through_the_steps_in_order_and_returns_the_score(self):
        fake = FakeTCA()
        result = client(fake).check(ref="arview-abc", pdf=PDF)
        self.assertEqual((result.submission_id, result.score), ("sub1", 0.31))
        steps = [(c["method"], c["path"]) for c in fake.calls]
        self.assertEqual(steps[0], ("POST", "/submissions"))
        self.assertEqual(steps[1], ("PUT", "/submissions/sub1/original"))
        self.assertLess(steps.index(("PUT", "/submissions/sub1/original")), steps.index(("PUT", "/submissions/sub1/similarity")))
        self.assertFalse([s for s in steps if s[1].endswith("/index")], "never asks Turnitin to keep the manuscript")
        self.assertEqual(fake.calls[1]["body"], PDF)  # the file is sent as is

    def test_every_call_carries_the_key_and_integration_headers(self):
        fake = FakeTCA()
        client(fake).check(ref="arview-abc", pdf=PDF)
        for c in fake.calls:
            self.assertEqual(c["headers"]["Authorization"], f"Bearer {KEY}")
            self.assertEqual(c["headers"]["X-Turnitin-Integration-Name"], "Arview")
            self.assertEqual(c["headers"]["X-Turnitin-Integration-Version"], "1.0")

    def test_only_an_opaque_reference_is_sent_as_owner_and_submitter(self):
        fake = FakeTCA()
        ref = turnitin.opaque_ref()
        client(fake).check(ref=ref, pdf=PDF)
        body = json.loads(fake.calls[0]["body"])
        self.assertEqual((body["owner"], body["submitter"], body["title"]), (ref, ref, ref))
        self.assertTrue(ref.startswith("arview-"))
        self.assertNotEqual(turnitin.opaque_ref(), turnitin.opaque_ref())
        self.assertEqual(body["eula"]["version"], "v1beta")

    def test_a_processing_error_is_an_error_not_a_pass(self):
        fake = FakeTCA(sub_states=({"status": "ERROR", "error_code": "UNSUPPORTED_FILETYPE"},))
        with self.assertRaisesRegex(turnitin.TurnitinError, "UNSUPPORTED_FILETYPE"):
            client(fake).check(ref="r", pdf=PDF)

    def test_it_gives_up_when_turnitin_never_finishes(self):
        fake, clock = FakeTCA(sub_states=("PROCESSING",)), Clock()
        with self.assertRaisesRegex(turnitin.TurnitinError, "did not finish processing the file within 60 seconds"):
            client(fake, clock, timeout_s=60).check(ref="r", pdf=PDF)
        self.assertGreaterEqual(clock.now, 60)

    def test_a_refused_key_is_reported_without_the_key(self):
        def refuse(method, url, headers, body):
            return 401, {}, {}
        with self.assertRaises(turnitin.TurnitinError) as ctx:
            client(refuse).check(ref="r", pdf=PDF)
        self.assertIn("refused the API key", str(ctx.exception))
        self.assertNotIn(KEY, str(ctx.exception))

    def test_a_rate_limit_waits_as_told_and_retries(self):
        fake, clock = FakeTCA(rate_limit_first=True), Clock()
        self.assertEqual(client(fake, clock).check(ref="r", pdf=PDF).score, 0.31)
        self.assertEqual(clock.slept[0], 7.0)  # Retry-After

    def test_an_unexpected_status_is_an_error(self):
        with self.assertRaisesRegex(turnitin.TurnitinError, "answered 500"):
            client(FakeTCA(create_status=500)).check(ref="r", pdf=PDF)

    def test_a_missing_or_impossible_score_is_an_error(self):
        for bad in ({"status": "COMPLETE"}, {"status": "COMPLETE", "overall_match_percentage": 140},
                    {"status": "COMPLETE", "overall_match_percentage": "high"}):
            with self.assertRaisesRegex(turnitin.TurnitinError, "usable similarity score", msg=str(bad)):
                client(FakeTCA(sim_states=(bad,))).check(ref="r", pdf=PDF)


def paper():
    return {"title": "A real manuscript title", "abstract": "A", "keywords": [], "runs": [], "audit": []}


class Stage(unittest.TestCase):
    def setUp(self):
        for name, value in (("TURNITIN_ENABLED", True), ("TURNITIN_URL", "https://tenant.turnitin.com/api/v1"),
                            ("TURNITIN_API_KEY", KEY), ("TURNITIN_EULA_VERSION", "v1beta"),
                            ("TURNITIN_THRESHOLD", 0.25), ("TURNITIN_POLL_S", 0.0)):
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(pipeline, "_stored_pdf", return_value=PDF)
        p.start()
        self.addCleanup(p.stop)

    def run_with(self, fake, sub=None):
        sub = sub or paper()
        flagged = pipeline.run_plagiarism_turnitin(sub, transport=fake)
        return flagged, sub["runs"][-1]

    def test_a_score_at_or_above_the_threshold_goes_to_the_editor(self):
        flagged, run = self.run_with(FakeTCA(sim_states=({"status": "COMPLETE", "overall_match_percentage": 25},)))
        self.assertTrue(flagged)
        self.assertEqual((run["score"], run["modelVersion"]), (0.25, "turnitin-tca"))
        self.assertIn("at or above threshold", run["summary"])

    def test_a_low_score_passes_and_the_evidence_names_the_submission(self):
        flagged, run = self.run_with(FakeTCA(sim_states=({"status": "COMPLETE", "overall_match_percentage": 6},)))
        self.assertFalse(flagged)
        self.assertEqual(run["score"], 0.06)
        self.assertIn("Turnitin submission: sub1", run["evidence"])

    def test_a_failed_check_is_escalated_never_passed(self):
        flagged, run = self.run_with(FakeTCA(sub_states=({"status": "ERROR", "error_code": "CORRUPT_FILE"},)))
        self.assertTrue(flagged)
        self.assertIsNone(run["score"])
        self.assertIn("Turnitin check failed", run["summary"])
        self.assertIn("by hand", " ".join(run["evidence"]))

    def test_a_paper_with_no_pdf_is_escalated(self):
        with mock.patch.object(pipeline, "_stored_pdf", return_value=None):
            flagged, run = self.run_with(FakeTCA())
        self.assertTrue(flagged)
        self.assertIn("no PDF is stored", run["summary"])

    def test_switched_on_but_not_configured_is_escalated_with_a_clear_reason(self):
        with mock.patch.object(config, "TURNITIN_API_KEY", ""):
            flagged, run = self.run_with(FakeTCA())
        self.assertTrue(flagged)
        self.assertIn("TURNITIN_API_KEY", run["summary"])

    def test_the_stage_runs_turnitin_only_when_switched_on(self):
        fake = FakeTCA(sim_states=({"status": "COMPLETE", "overall_match_percentage": 3},))
        with mock.patch.object(pipeline, "run_plagiarism_turnitin", wraps=pipeline.run_plagiarism_turnitin) as real:
            with mock.patch.object(turnitin, "urllib_transport", return_value=fake):
                pipeline.run_plagiarism(paper())
            self.assertTrue(real.called)
        with mock.patch.object(config, "TURNITIN_ENABLED", False):
            sub = paper()
            pipeline.run_plagiarism(sub)
            self.assertEqual(sub["runs"][-1]["modelVersion"], pipeline.MODEL)  # the mock


if __name__ == "__main__":
    unittest.main()
