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

    def test_an_unreadable_stored_pdf_is_escalated_not_raised(self):
        for exc in (FileNotFoundError("/secret/path/x.pdf"), PermissionError("denied")):
            with mock.patch.object(pipeline, "_stored_pdf", side_effect=exc):
                flagged, run = self.run_with(FakeTCA())
            self.assertTrue(flagged)
            self.assertIsNone(run["score"])
            self.assertIn("could not be read", run["summary"])
            self.assertNotIn("/secret/path", json.dumps(run))  # no server paths shown to the editor

    def test_an_unexpected_error_is_escalated_with_a_generic_message(self):
        for exc in (KeyError("overall_match_percentage"), UnicodeEncodeError("ascii", "é", 0, 1, "bad header")):
            with mock.patch.object(turnitin, "from_config", side_effect=exc), self.assertLogs(pipeline.log, "ERROR"):
                flagged, run = self.run_with(FakeTCA())
            self.assertTrue(flagged)
            self.assertIsNone(run["score"])
            self.assertIn("unexpected error", run["summary"])
            self.assertNotIn("overall_match_percentage", json.dumps(run))  # the detail goes to the log only

    def test_a_boolean_or_non_finite_score_is_not_a_score(self):
        for bad in (True, False, float("nan"), float("inf"), -1, 101, "31", None):
            fake = FakeTCA(sim_states=({"status": "COMPLETE", "overall_match_percentage": bad},))
            with self.assertRaises(turnitin.TurnitinError, msg=repr(bad)):
                client(fake).check(ref="arview-abc", pdf=PDF)
        flagged, run = self.run_with(FakeTCA(sim_states=({"status": "COMPLETE", "overall_match_percentage": True},)))
        self.assertTrue(flagged)  # a paper with a bogus score is escalated, never passed as clean
        self.assertIn("no usable similarity score", run["summary"])


class Responses(unittest.TestCase):
    def test_a_body_that_is_not_a_json_object_is_a_turnitin_error(self):
        for raw in (b"<html>Bad gateway</html>", b"\xff\xfe", b'{"id": ', b"[1, 2]", b'"text"'):
            with self.assertRaises(turnitin.TurnitinError, msg=raw):
                turnitin._decode(raw)
        self.assertEqual(turnitin._decode(b""), {})
        self.assertEqual(turnitin._decode(b'{"id": "x"}'), {"id": "x"})

    def _urlopen_returning(self, body, status=200):
        class Resp:
            def __init__(self):
                self.status = status
                self.headers = {}

            def read(self):
                return body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return mock.patch.object(turnitin.urllib.request, "urlopen", return_value=Resp())

    def test_html_from_a_proxy_on_a_200_is_escalated_by_the_stage(self):
        with self._urlopen_returning(b"<html>maintenance</html>"):
            with self.assertRaises(turnitin.TurnitinError):
                turnitin.urllib_transport()("GET", "https://t/api/v1/x", {}, None)
        with mock.patch.object(config, "TURNITIN_ENABLED", True), \
                mock.patch.object(config, "TURNITIN_URL", "https://tenant.turnitin.com/api/v1"), \
                mock.patch.object(config, "TURNITIN_API_KEY", KEY), mock.patch.object(config, "TURNITIN_EULA_VERSION", "v1"), \
                mock.patch.object(pipeline, "_stored_pdf", return_value=PDF), \
                self._urlopen_returning(b"<html>maintenance</html>"):
            sub = paper()
            self.assertTrue(pipeline.run_plagiarism(sub))  # no exception: the editor gets a checkpoint
            self.assertIn("Turnitin check failed", sub["runs"][-1]["summary"])
            self.assertNotIn(KEY, json.dumps(sub["runs"][-1]))

    def test_retry_after_is_read_whatever_its_case(self):
        for header in ("retry-after", "RETRY-AFTER", "Retry-After"):
            fake, clock = FakeTCA(), Clock()
            real = fake.__call__
            first = [True]

            def transport(method, url, headers, body, real=real, first=first, header=header):
                if method == "POST" and first[0]:
                    first[0] = False
                    return 429, {header: "20"}, {}
                return real(method, url, headers, body)
            client(transport, clock).check(ref="arview-abc", pdf=PDF)
            self.assertEqual(clock.slept[0], 20.0, header)

    def test_an_unusable_retry_after_falls_back_to_backoff(self):
        for value in ("Wed, 21 Oct 2026 07:28:00 GMT", ""):
            fake, clock, first = FakeTCA(), Clock(), [True]

            def transport(method, url, headers, body, first=first, value=value, real=fake.__call__):
                if method == "POST" and first[0]:
                    first[0] = False
                    return 429, {"Retry-After": value}, {}
                return real(method, url, headers, body)
            client(transport, clock).check(ref="arview-abc", pdf=PDF)
            self.assertEqual(clock.slept[0], 1.0)

    def test_empty_optional_settings_do_not_stop_startup(self):
        import os
        import subprocess
        import sys
        env = {**os.environ, "TURNITIN_TIMEOUT_S": "", "TURNITIN_POLL_S": " ", "TURNITIN_THRESHOLD": "", "TURNITIN_ENABLED": ""}
        code = "from app import config; print(config.TURNITIN_TIMEOUT_S, config.TURNITIN_POLL_S, config.TURNITIN_THRESHOLD)"
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=os.path.dirname(__file__))
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "120.0 3.0 0.25"), out.stderr)

    def test_a_malformed_setting_only_matters_when_turnitin_is_on(self):
        import os
        import subprocess
        import sys
        code = "from app import config; print(config.TURNITIN_THRESHOLD)"
        run = lambda on: subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,  # noqa: E731
                                        cwd=os.path.dirname(__file__),
                                        env={**os.environ, "TURNITIN_THRESHOLD": "abc", "TURNITIN_ENABLED": on})
        off, on = run(""), run("1")
        self.assertEqual((off.returncode, off.stdout.strip()), (0, "0.25"))
        self.assertNotEqual(on.returncode, 0)
        self.assertIn("TURNITIN_THRESHOLD", on.stderr)

    def test_a_response_cut_short_mid_body_is_a_turnitin_error(self):
        import http.client
        import urllib.error

        class Cut:
            status, headers = 200, {}

            def read(self):
                raise http.client.IncompleteRead(b"partial")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(turnitin.urllib.request, "urlopen", return_value=Cut()):
            with self.assertRaises(turnitin.TurnitinError) as ctx:
                turnitin.urllib_transport()("GET", "https://t/api/v1/x", {}, None)
        self.assertIn("IncompleteRead", str(ctx.exception))
        self.assertNotIn("partial", str(ctx.exception))  # nothing from the body in the message

        err = urllib.error.HTTPError("https://t/api/v1/x", 503, "busy", {}, None)
        err.read = mock.Mock(side_effect=http.client.IncompleteRead(b""))
        with mock.patch.object(turnitin.urllib.request, "urlopen", side_effect=err):
            status, _, payload = turnitin.urllib_transport()("GET", "https://t/api/v1/x", {}, None)
        self.assertEqual((status, payload), (503, {}))  # an unreadable error body keeps the status code

    def test_a_truncated_body_in_the_stage_is_escalated(self):
        import http.client

        class Cut:
            status, headers = 200, {}

            def read(self):
                raise http.client.IncompleteRead(b"")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(config, "TURNITIN_ENABLED", True), \
                mock.patch.object(config, "TURNITIN_URL", "https://tenant.turnitin.com/api/v1"), \
                mock.patch.object(config, "TURNITIN_API_KEY", KEY), mock.patch.object(config, "TURNITIN_EULA_VERSION", "v1"), \
                mock.patch.object(pipeline, "_stored_pdf", return_value=PDF), \
                mock.patch.object(turnitin.urllib.request, "urlopen", return_value=Cut()):
            sub = paper()
            self.assertTrue(pipeline.run_plagiarism(sub))  # escalated, not raised
        self.assertIn("Turnitin check failed", sub["runs"][-1]["summary"])


ENV_BASE = {"TURNITIN_ENABLED": "1"}


def load_settings(**env):
    """Import app.config in a fresh process with the given TURNITIN_* values, and report what it loaded."""
    import os
    import subprocess
    import sys
    code = ("from app import config as c; print(c.TURNITIN_THRESHOLD, c.TURNITIN_TIMEOUT_S, c.TURNITIN_POLL_S)")
    full = {k: v for k, v in os.environ.items() if not k.startswith("TURNITIN_")}
    full.update(ENV_BASE)
    full.update(env)
    return subprocess.run([sys.executable, "-c", code], env=full, capture_output=True, text=True,
                          cwd=os.path.dirname(os.path.abspath(__file__)))


class SettingBounds(unittest.TestCase):
    def test_a_non_finite_or_out_of_range_threshold_stops_startup_when_on(self):
        for bad in ("nan", "inf", "-inf", "1.5", "-0.1", "abc"):
            out = load_settings(TURNITIN_THRESHOLD=bad)
            self.assertNotEqual(out.returncode, 0, bad)
            self.assertIn("TURNITIN_THRESHOLD", out.stderr)

    def test_the_threshold_bounds_are_inclusive_and_accepted(self):
        for ok in ("0", "0.25", "1"):
            out = load_settings(TURNITIN_THRESHOLD=ok)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(float(out.stdout.split()[0]), float(ok))

    def test_timeout_must_be_finite_and_positive(self):
        for bad in ("nan", "inf", "0", "-5"):
            out = load_settings(TURNITIN_TIMEOUT_S=bad)
            self.assertNotEqual(out.returncode, 0, bad)
            self.assertIn("TURNITIN_TIMEOUT_S", out.stderr)

    def test_poll_interval_must_be_finite_and_not_negative(self):
        for bad in ("nan", "inf", "-1"):
            out = load_settings(TURNITIN_POLL_S=bad)
            self.assertNotEqual(out.returncode, 0, bad)
            self.assertIn("TURNITIN_POLL_S", out.stderr)
        out = load_settings(TURNITIN_POLL_S="0")  # zero polling is allowed
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.split()[2], "0.0")

    def test_bad_values_are_ignored_when_turnitin_is_off(self):
        out = load_settings(TURNITIN_ENABLED="", TURNITIN_THRESHOLD="nan", TURNITIN_TIMEOUT_S="-5", TURNITIN_POLL_S="inf")
        self.assertEqual((out.returncode, out.stdout.split()), (0, ["0.25", "120.0", "3.0"]), out.stderr)


if __name__ == "__main__":
    unittest.main()
