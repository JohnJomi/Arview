"""Turnitin Core API (TCA) client for the plagiarism stage. Off until the licence and consent wording exist.

READ THIS BEFORE GOING LIVE. Turnitin's API reference is only given to licensed customers, so this was written
without it. The routes below (create submission, upload original, get submission, request and get similarity
report) come from public SDK listings and Turnitin's public integration guides; the request and response
FIELD NAMES come from memory of the TCA design. Nothing here has been run against Turnitin. Every API-specific
detail lives in this file, marked `# TCA:`, so confirming it is a matter of checking those lines against the
Swagger reference that comes with the licence, and running the one real-service test in test_turnitin.py.

What the app does with it (see pipeline.run_plagiarism_turnitin):
  * It never decides alone. A score at or above TURNITIN_THRESHOLD, and any failure, goes to the editor.
    A failed check is never treated as a pass.
  * The manuscript PDF leaves our servers, so TURNITIN_ENABLED must be set on purpose.
  * Only an opaque reference is sent as owner and submitter, never an author's name or e-mail.
  * We never ask Turnitin to add the manuscript to its repository (no index call); confirm that default
    with Turnitin, because unpublished manuscripts are confidential.
Polling is used instead of webhooks, so no public callback URL is needed. It runs inside the upload request,
which is fine for a trial; a task queue (a later release) is the proper home for the waiting.
"""
import http.client
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

from . import config


class TurnitinError(RuntimeError):
    """The check could not be completed. The message is shown to the editor, so it must hold no secrets."""


@dataclass
class Result:
    submission_id: str
    score: float          # 0..1, Turnitin's overall match percentage divided by 100
    raw: dict             # the similarity response, kept for the audit trail


Transport = Callable[[str, str, dict, Optional[bytes]], tuple[int, dict, dict]]
"""(method, url, headers, body) -> (status, response headers, parsed JSON body or {})"""


def _decode(raw: bytes) -> dict:
    """The JSON object in a response body. Anything else (HTML from a proxy, a truncated body) is an error."""
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError both subclass it
        raise TurnitinError("Turnitin sent a response that is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise TurnitinError("Turnitin sent an unexpected response shape")
    return payload


def urllib_transport(timeout: float = 30.0) -> Transport:
    def send(method: str, url: str, headers: dict, body: Optional[bytes]):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()  # a connection cut mid-body raises http.client.IncompleteRead
                return resp.status, dict(resp.headers), _decode(raw)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except (http.client.HTTPException, OSError):
                raw = b""  # the error body is optional; the status code is what matters
            try:
                return exc.code, dict(exc.headers), _decode(raw)
            except TurnitinError:
                return exc.code, dict(exc.headers), {}
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            raise TurnitinError(f"could not reach Turnitin ({type(exc).__name__})") from exc
    return send


class Client:
    def __init__(self, base_url: str, api_key: str, *, integration_name: str, integration_version: str,
                 eula_version: str, transport: Optional[Transport] = None, timeout_s: float = 120.0,
                 poll_s: float = 3.0, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self.base = base_url.rstrip("/")
        self.eula_version = eula_version
        self.transport = transport or urllib_transport()
        self.timeout_s, self.poll_s, self.sleep, self.clock = timeout_s, poll_s, sleep, clock
        self._headers = {  # TCA: bearer key plus the two integration headers Turnitin asks every client to send
            "Authorization": f"Bearer {api_key}",
            "X-Turnitin-Integration-Name": integration_name,
            "X-Turnitin-Integration-Version": integration_version,
        }

    # -- one HTTP call ------------------------------------------------------------------------------------
    def _call(self, method: str, path: str, *, json_body: Optional[dict] = None, data: Optional[bytes] = None,
              extra: Optional[dict] = None, expect=(200, 201, 202)) -> dict:
        headers = {**self._headers, **(extra or {})}
        body = data
        if json_body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(json_body).encode()
        for attempt in range(4):
            status, resp_headers, payload = self.transport(method, f"{self.base}{path}", headers, body)
            if status == 429 and attempt < 3:  # TCA: rate limited; wait and retry, at most three times
                lowered = {str(k).lower(): v for k, v in resp_headers.items()}
                try:
                    wait = float(lowered.get("retry-after", 2 ** attempt))
                except (TypeError, ValueError):  # an HTTP-date form; fall back to backoff
                    wait = float(2 ** attempt)
                self.sleep(min(max(wait, 0.0), 30.0))
                continue
            break
        if status in (401, 403):
            raise TurnitinError("Turnitin refused the API key (check the key and the integration instance)")
        if status not in expect:
            raise TurnitinError(f"Turnitin answered {status} to {method} {path.split('/')[1] if '/' in path else path}")
        return payload

    def _wait(self, path: str, done: Callable[[dict], bool], what: str) -> dict:
        """Poll `path` until `done(payload)`, or the overall time runs out."""
        deadline = self.clock() + self.timeout_s
        while True:
            payload = self._call("GET", path, expect=(200,))
            if payload.get("status") == "ERROR" or payload.get("error_code"):  # TCA: failure in either object
                raise TurnitinError(f"Turnitin could not process the file ({payload.get('error_code', 'unknown error')})")
            if done(payload):
                return payload
            if self.clock() >= deadline:
                raise TurnitinError(f"Turnitin did not finish {what} within {int(self.timeout_s)} seconds")
            self.sleep(self.poll_s)

    # -- the whole check ----------------------------------------------------------------------------------
    def check(self, *, ref: str, pdf: bytes) -> Result:
        """Submit one PDF and return its similarity. `ref` is an opaque id, not a person's name."""
        created = self._call("POST", "/submissions", json_body={  # TCA: create the submission record
            "owner": ref, "title": ref, "submitter": ref,
            "owner_default_permission_set": "LEARNER", "submitter_default_permission_set": "INSTRUCTOR",
            "eula": {"version": self.eula_version, "language": "en-US",
                     "accepted_timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        })
        sid = created.get("id")
        if not sid:
            raise TurnitinError("Turnitin did not return a submission id")

        self._call("PUT", f"/submissions/{sid}/original", data=pdf, extra={  # TCA: raw bytes, filename header
            "Content-Type": "binary/octet-stream",
            "Content-Disposition": 'inline; filename="manuscript.pdf"'}, expect=(200, 202))
        self._wait(f"/submissions/{sid}", lambda p: p.get("status") == "COMPLETE", "processing the file")

        self._call("PUT", f"/submissions/{sid}/similarity", json_body={  # TCA: ask for a report
            "generation_settings": {"search_repositories": ["INTERNET", "PUBLICATION", "CROSSREF", "SUBMITTED_WORK"]},
            "view_settings": {"exclude_quotes": True, "exclude_bibliography": True},
        }, expect=(200, 202))
        report = self._wait(f"/submissions/{sid}/similarity", lambda p: p.get("status") == "COMPLETE",
                            "the similarity report")
        pct = report.get("overall_match_percentage")  # TCA: 0..100
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100:
            raise TurnitinError("Turnitin returned no usable similarity score")
        return Result(submission_id=sid, score=round(pct / 100, 4), raw=report)


def configured() -> bool:
    return bool(config.TURNITIN_URL and config.TURNITIN_API_KEY and config.TURNITIN_EULA_VERSION)


def from_config(transport: Optional[Transport] = None) -> Client:
    if not configured():
        raise TurnitinError("Turnitin is switched on but TURNITIN_URL, TURNITIN_API_KEY or TURNITIN_EULA_VERSION is missing")
    return Client(config.TURNITIN_URL, config.TURNITIN_API_KEY, integration_name=config.TURNITIN_INTEGRATION_NAME,
                  integration_version=config.TURNITIN_INTEGRATION_VERSION, eula_version=config.TURNITIN_EULA_VERSION,
                  transport=transport, timeout_s=config.TURNITIN_TIMEOUT_S, poll_s=config.TURNITIN_POLL_S)


def opaque_ref() -> str:
    """What Turnitin sees as owner and submitter: unrelated to the author or the paper."""
    return f"arview-{uuid.uuid4().hex[:16]}"
