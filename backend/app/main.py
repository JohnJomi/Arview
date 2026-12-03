"""FastAPI gateway (architecture.md §10).

Phase 1 limits: in-memory store (restart resets), demo accounts only (auth.py),
only extracted PDF text is kept, stages other than scope are mocks.
"""
import uuid
from typing import Literal, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from . import auth, pipeline, scope, seed

app = FastAPI(title="Journal Review API")


@app.on_event("startup")
def warm_scope_model():
    """Load SPECTER2 and the AMJ profile now, so the first upload is not slow."""
    try:
        scope.profile()
    except Exception as exc:  # the scope stage falls back to keyword rules
        print(f"Scope model not loaded at startup: {exc}")
db: dict = seed.build()
MAX_BYTES = 20 * 1024 * 1024
editor = [Depends(auth.require("admin"))]


class Login(BaseModel):
    email: str
    password: str


@app.post("/api/auth/login")
def log_in(body: Login):
    return auth.login(body.email, body.password)


def get(sid: str) -> dict:
    if sid not in db:
        raise HTTPException(404, "Submission not found")
    return db[sid]


def author_view(sub: dict) -> dict:
    """No reviewer names, scores or audit trail: authors always get this shape."""
    return {**sub, "runs": [{"stage": r["stage"]} for r in sub["runs"]],
            "audit": [], "shortlist": [], "assignments": []}


@app.get("/api/submissions")
def list_submissions(user: dict = Depends(auth.require("author", "admin"))):
    subs = sorted(db.values(), key=lambda s: s["createdAt"], reverse=True)
    if user["role"] == "admin":
        return subs
    return [author_view(s) for s in subs if s["authorId"] == user["id"]]


@app.get("/api/submissions/{sid}")
def get_submission(sid: str, user: dict = Depends(auth.require("author", "admin"))):
    if user["role"] == "admin":
        return get(sid)
    sub = db.get(sid)
    if not sub or sub["authorId"] != user["id"]:
        raise HTTPException(404, "Submission not found")  # same answer, so ids are not confirmed
    return author_view(sub)


@app.post("/api/submissions", status_code=201)
async def create_submission(
    title: str = Form(...), abstract: str = Form(...), keywords: str = Form(""),
    file: UploadFile = File(...), user: dict = Depends(auth.require("author")),
):
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 20 MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(422, "File is not a PDF")
    if not title.strip() or not abstract.strip():
        raise HTTPException(422, "Title and abstract are required")
    try:
        text = scope.extract_text(data)
    except scope.ExtractionError as exc:
        raise HTTPException(422, str(exc))
    sub = seed.new_submission(
        f"s-{uuid.uuid4().hex[:8]}", user["id"], user["institution"], title.strip(), abstract.strip(),
        [k.strip() for k in keywords.split(",") if k.strip()], file.filename, len(data), text)
    db[sub["id"]] = sub
    return author_view(sub)


class Decision(BaseModel):
    action: Literal["approve", "override", "rerun"]
    reason: str = ""
    subdomains: Optional[list[str]] = None
    reviewerIds: Optional[list[str]] = None


@app.post("/api/submissions/{sid}/stages/{stage}/decision", dependencies=editor)
def decide(sid: str, stage: str, d: Decision):
    """scope/plagiarism: approve = confirm the flag (desk reject), override = continue.
    classification/reviewers: approve = accept (optionally edited) and continue."""
    sub = get(sid)
    if pipeline.GATE.get(sub["state"]) != stage:
        raise HTTPException(409, f"Submission is not waiting on the {stage} stage")
    reason = d.reason.strip()
    flag_gate = stage in ("scope", "plagiarism")
    if (d.action != "approve" or flag_gate) and not reason:
        raise HTTPException(422, "A reason is required")
    if d.action == "override" and not flag_gate:
        raise HTTPException(422, "Edit the values and approve instead of overriding")

    if d.reviewerIds is not None and not (stage == "reviewers" and d.action == "approve"):
        raise HTTPException(422, "reviewerIds only applies when approving a shortlist")
    if d.subdomains is not None and not (stage == "classification" and d.action == "approve"):
        raise HTTPException(422, "subdomains only applies when accepting labels")

    # Validate everything before writing, so a rejected request leaves no audit entry.
    chosen = []
    if stage == "reviewers" and d.action == "approve":
        wanted = set(d.reviewerIds or [])
        chosen = [r for r in sub["shortlist"] if r["id"] in wanted]
        if not chosen or len(chosen) != len(wanted):
            raise HTTPException(422, "Choose at least one reviewer from the shortlist")
    labels = [x.strip() for x in d.subdomains or [] if x.strip()]
    if stage == "classification" and d.action == "approve" and d.subdomains is not None and not labels:
        raise HTTPException(422, "At least one subdomain is required")

    pipeline.audit(sub, "Editor", f"{stage}: {d.action}", reason)
    if d.action == "rerun":
        pipeline.advance(sub, stage)
    elif flag_gate:
        if d.action == "approve":
            sub["state"] = "DESK_REJECTED"
        else:
            pipeline.advance(sub, pipeline.STAGES[pipeline.STAGES.index(stage) + 1])
    elif stage == "classification":
        if labels and labels != sub["labels"]["subdomains"]:
            pipeline.audit(sub, "Editor", "labels corrected",
                           f"{', '.join(sub['labels']['subdomains'])} -> {', '.join(labels)}")
            sub["labels"]["subdomains"] = labels
        pipeline.advance(sub, "reviewers")
    else:
        sub["shortlist"] = chosen
        sub["state"] = "IN_REVIEW"
        # A reviewer who declined earlier can be chosen again; the audit log keeps the history.
        sub["assignments"] = [a for a in sub["assignments"] if a["reviewerId"] not in wanted]
        for _ in range(min(2, len(chosen))):
            pipeline.invite_next(sub)
    return sub


class Response(BaseModel):
    status: Literal["accepted", "declined", "completed"]


def apply_response(sub: dict, reviewer_id: str, status: str, simulated: bool) -> dict:
    a = next((a for a in sub["assignments"] if a["reviewerId"] == reviewer_id), None)
    allowed = {"invited": ("accepted", "declined"), "accepted": ("completed",)}
    if sub["state"] != "IN_REVIEW" or not a or status not in allowed.get(a["status"], ()):
        raise HTTPException(409, "That response is not valid now")
    a["status"] = status
    pipeline.audit(sub, a["name"], f"review {status}" + (" (simulated)" if simulated else ""))
    if status == "declined":
        pipeline.invite_next(sub)
    live = [x["status"] for x in sub["assignments"] if x["status"] != "declined"]
    if not live:
        # Nobody left on the approved list: hand it back to the editor with a fresh ranking.
        pipeline.advance(sub, "reviewers")
    elif all(s == "completed" for s in live):
        sub["state"] = "AWAITING_DECISION"
    return sub


@app.post("/api/submissions/{sid}/assignments/{reviewer_id}", dependencies=editor)
def reviewer_response(sid: str, reviewer_id: str, r: Response):
    """Lets the editor simulate a reviewer who has no portal account."""
    return apply_response(get(sid), reviewer_id, r.status, simulated=True)


def reviewer_view(sub: dict, rid: str) -> dict:
    """Double-blind: the manuscript and this reviewer's own status only."""
    mine = next(a for a in sub["assignments"] if a["reviewerId"] == rid)
    return {"id": sub["id"], "title": sub["title"], "abstract": sub["abstract"],
            "keywords": sub.get("keywords", []), "fileName": sub.get("fileName"),
            "createdAt": sub["createdAt"], "subdomains": sub.get("labels", {}).get("subdomains", []),
            "status": mine["status"], "open": sub["state"] == "IN_REVIEW"}


def assigned(user: dict) -> list[dict]:
    rid = user.get("reviewerId")
    return [s for s in db.values() if any(a["reviewerId"] == rid for a in s["assignments"])]


@app.get("/api/reviewer/assignments")
def my_assignments(user: dict = Depends(auth.require("reviewer"))):
    subs = sorted(assigned(user), key=lambda s: s["createdAt"], reverse=True)
    return [reviewer_view(s, user["reviewerId"]) for s in subs]


@app.post("/api/reviewer/assignments/{sid}")
def respond_as_reviewer(sid: str, r: Response, user: dict = Depends(auth.require("reviewer"))):
    sub = next((s for s in assigned(user) if s["id"] == sid), None)
    if not sub:
        raise HTTPException(404, "Assignment not found")
    return reviewer_view(apply_response(sub, user["reviewerId"], r.status, simulated=False), user["reviewerId"])


class Final(BaseModel):
    decision: Literal["accept", "revise", "reject"]
    reason: str


@app.post("/api/submissions/{sid}/final-decision", dependencies=editor)
def final_decision(sid: str, f: Final):
    sub = get(sid)
    if sub["state"] != "AWAITING_DECISION":
        raise HTTPException(409, "Reviews are not complete")
    if not f.reason.strip():
        raise HTTPException(422, "A reason is required")
    sub["state"], sub["decision"] = "DECIDED", f.decision
    pipeline.audit(sub, "Editor", f"final decision: {f.decision}", f.reason.strip())
    return sub
