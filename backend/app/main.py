"""FastAPI gateway (architecture.md §10).

Data is in PostgreSQL (models.py) and PDFs in file storage (storage.py).
Sign-in and accounts live in auth.py. Stages other than scope are mocks unless Turnitin / a model is switched on.
"""
import hashlib
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response as FileDownload
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import auth, pipeline, scope, store, taxonomy
from .db import get_session
from .models import CorrectionLabel, Reviewer, Submission, User
from .storage import files

app = FastAPI(title="Journal Review API")


@app.on_event("startup")
def warm_scope_model():
    """Load SPECTER2 and the AMJ profile now, so the first upload is not slow."""
    try:
        scope.profile()
    except Exception as exc:  # the scope stage falls back to keyword rules
        print(f"Scope model not loaded at startup: {exc}")
MAX_BYTES = 20 * 1024 * 1024
editor = [Depends(auth.require("admin"))]


def no_nul(value):
    """PostgreSQL text cannot hold NUL characters."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    return [no_nul(v) for v in value] if isinstance(value, list) else value


class Login(BaseModel):
    email: str
    password: str


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


@app.post("/api/auth/login")
def log_in(body: Login, request: Request, session: Session = Depends(get_session)):
    return auth.login(session, body.email, body.password, client_ip(request))


class Register(BaseModel):
    name: str = Field(max_length=200)
    email: str = Field(max_length=320)
    institution: str = Field(max_length=300)
    password: str = Field(max_length=auth.MAX_PASSWORD + 1)


@app.post("/api/auth/register", status_code=201)
def register(body: Register, request: Request, session: Session = Depends(get_session)):
    """Authors sign themselves up. Reviewers and admins only come from an admin's invitation."""
    return auth.register_author(session, name=body.name, email=body.email, institution=body.institution,
                                password=body.password, ip=client_ip(request))


class SetPassword(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(max_length=auth.MAX_PASSWORD + 1)


@app.post("/api/auth/set-password")
def set_password(body: SetPassword, session: Session = Depends(get_session)):
    """Redeem an invitation or reset link. Signs the person in."""
    return auth.set_password_with_link(session, body.token, body.password)


class ChangePassword(BaseModel):
    current: str = Field(max_length=auth.MAX_PASSWORD + 1)
    new: str = Field(max_length=auth.MAX_PASSWORD + 1)


@app.post("/api/auth/password")
def change_password(body: ChangePassword, user: dict = Depends(auth.current_user),
                    session: Session = Depends(get_session)):
    return auth.change_password(session, user["id"], body.current, body.new)


def user_row(session: Session, user: User) -> dict:
    return {**auth.public(user), "active": user.active, "pending": user.password_hash is None,
            "submissions": session.scalar(select(func.count()).select_from(Submission)
                                          .where(Submission.author_id == user.id))}


@app.get("/api/admin/users", dependencies=editor)
def list_users(session: Session = Depends(get_session)):
    users = session.scalars(select(User).order_by(User.joined, User.id))
    return [user_row(session, u) for u in users]


class Invite(BaseModel):
    name: str = Field(max_length=200)
    email: str = Field(max_length=320)
    institution: str = Field(max_length=300)
    role: Literal["author", "reviewer", "admin"]
    domains: list[str] = Field(default_factory=list, max_length=20)
    cap: int = Field(default=4, ge=1, le=20)


def invitation(user: User, token: str) -> dict:
    # No e-mail is sent yet (STATUS.md): the admin hands this link over. It is shown once and cannot be recovered.
    return {"user": auth.public(user), "link": f"/set-password?token={token}", "expiresInHours": 72}


@app.post("/api/admin/users", status_code=201, dependencies=editor)
def invite_user(body: Invite, session: Session = Depends(get_session)):
    email, name, institution = auth.normalise_email(body.email), body.name.strip(), body.institution.strip()
    if not name or not institution:
        raise HTTPException(422, "Name and institution are required")
    if not auth.EMAIL.match(email):
        raise HTTPException(422, "Enter a valid email address")
    domains = list(dict.fromkeys(d.strip() for d in body.domains if d.strip()))
    if body.role == "reviewer" and not domains:
        raise HTTPException(422, "Give the reviewer at least one area of expertise")
    if session.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(id=auth.new_user_id(), email=email, name=name, role=body.role, institution=institution,
                joined=datetime.now(timezone.utc).date())
    session.add(user)
    session.flush()
    if body.role == "reviewer":
        session.add(Reviewer(id="r" + uuid.uuid4().hex[:8], user_id=user.id, name=name, institution=institution,
                             domains=domains, workload=0, cap=body.cap))
    token = auth.issue_link(session, user, "invite")
    session.commit()
    return invitation(user, token)


def target_user(session: Session, uid: str) -> User:
    user = session.get(User, uid, with_for_update=True)
    if not user:
        raise HTTPException(404, "User not found")
    return user


@app.post("/api/admin/users/{uid}/link", dependencies=editor)
def new_link(uid: str, session: Session = Depends(get_session)):
    """A fresh set-password link (a forgotten password, or an invitation that expired)."""
    user = target_user(session, uid)
    if not user.active:
        raise HTTPException(409, "Reactivate the account first")
    token = auth.issue_link(session, user, "invite" if user.password_hash is None else "reset")
    session.commit()
    return invitation(user, token)


@app.post("/api/admin/users/{uid}/deactivate")
def deactivate_user(uid: str, admin: dict = Depends(auth.require("admin")), session: Session = Depends(get_session)):
    user = target_user(session, uid)
    if user.id == admin["id"]:
        raise HTTPException(409, "You cannot deactivate your own account")
    user.active = False  # open sessions stop working on their next request
    session.commit()
    return user_row(session, user)


@app.post("/api/admin/users/{uid}/reactivate", dependencies=editor)
def reactivate_user(uid: str, session: Session = Depends(get_session)):
    user = target_user(session, uid)
    user.active = True
    session.commit()
    return user_row(session, user)


def named(session: Session, subs: list) -> list[dict]:
    """The editor sees who wrote each paper, from the real user table."""
    ids = {s["authorId"] for s in subs}
    names = {u.id: u.name for u in session.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return [{**s, "authorName": names.get(s["authorId"])} for s in subs]


def get(session: Session, sid: str, lock: bool = False) -> store.Record:
    sub = store.load(session, sid, lock)
    if not sub:
        raise HTTPException(404, "Submission not found")
    return sub


def commit(session: Session, sub: store.Record) -> None:
    store.save(session, sub)
    session.commit()


def author_view(sub: dict) -> dict:
    """No reviewer names, scores, recommendations or audit trail: authors always get this shape.
    Once the paper is decided they also get each report's comments meant for them."""
    reviews = []
    if sub["state"] == "DECIDED":
        reviews = [{"commentsToAuthor": a["report"]["commentsToAuthor"]}
                   for a in sub["assignments"] if a.get("report")]
    return {**sub, "runs": [{"stage": r["stage"]} for r in sub["runs"]],
            "audit": [], "shortlist": [], "assignments": [], "reviews": reviews}


def pdf(file, sid: str) -> FileDownload:
    """A stored version as a download. The name never reuses the author's file name."""
    if file is None or not file.storage_key:
        raise HTTPException(404, "No PDF is stored for this paper (demo papers have none)")
    return FileDownload(files.read(file.storage_key), media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="manuscript-{sid}-v{file.version}.pdf"',
        "Cache-Control": "no-store"})


@app.get("/api/submissions")
def list_submissions(user: dict = Depends(auth.require("author", "admin")),
                     session: Session = Depends(get_session)):
    if user["role"] == "admin":
        return named(session, store.load_all(session))
    return [author_view(s) for s in store.load_all(session, author_id=user["id"])]


@app.get("/api/submissions/{sid}")
def get_submission(sid: str, user: dict = Depends(auth.require("author", "admin")),
                   session: Session = Depends(get_session)):
    if user["role"] == "admin":
        return named(session, [get(session, sid)])[0]
    sub = store.load(session, sid)
    if not sub or sub["authorId"] != user["id"]:
        raise HTTPException(404, "Submission not found")  # same answer, so ids are not confirmed
    return author_view(sub)


@app.get("/api/submissions/{sid}/manuscript")
def submission_pdf(sid: str, user: dict = Depends(auth.require("author", "admin")),
                   session: Session = Depends(get_session)):
    """Latest version, for the editor and the paper's own author."""
    sub = store.load(session, sid)
    if not sub or (user["role"] != "admin" and sub["authorId"] != user["id"]):
        raise HTTPException(404, "Submission not found")
    return pdf(sub.row.files[-1], sid)


@app.post("/api/submissions", status_code=201)
def create_submission(  # not async: extraction, the model and the database all block
    title: str = Form(...), abstract: str = Form(...), keywords: str = Form(""),
    file: UploadFile = File(...), user: dict = Depends(auth.require("author")),
    session: Session = Depends(get_session),
):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 20 MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(422, "File is not a PDF")
    # PostgreSQL text cannot hold NUL characters, which some PDFs and clients produce.
    title, abstract, keywords = (v.replace("\x00", "") for v in (title, abstract, keywords))
    if not title.strip() or not abstract.strip():
        raise HTTPException(422, "Title and abstract are required")
    try:
        text = scope.extract_text(data).replace("\x00", "")
    except scope.ExtractionError as exc:
        raise HTTPException(422, str(exc))
    sid = f"s-{uuid.uuid4().hex}"
    key = f"{sid}/v1.pdf"
    files.save(key, data)
    try:
        sub = store.create(
            session, sid=sid, author_id=user["id"], institution=user["institution"], title=title.strip(),
            abstract=abstract.strip(), keywords=[k.strip() for k in keywords.split(",") if k.strip()],
            file_name=(file.filename or "manuscript.pdf").replace("\x00", ""), size=len(data), text=text,
            storage_key=key, sha256=hashlib.sha256(data).hexdigest())
        session.flush()
    except Exception:
        files.delete(key)  # nothing was committed, so no row points at it
        raise
    # If COMMIT itself fails (say the connection drops), the row may still have been
    # committed, so the file is kept. `python -m app.cleanup` removes it later if no row has it.
    session.commit()
    return author_view(sub)


@app.get("/api/taxonomy", dependencies=editor)
def get_taxonomy():
    """The subdomains an editor may assign."""
    data = taxonomy.load()
    return {"version": data["version"], "subdomains": data["subdomains"]}


class Decision(BaseModel):
    action: Literal["approve", "override", "rerun"]
    reason: str = ""
    subdomains: Optional[list[str]] = None
    reviewerIds: Optional[list[str]] = None

    _clean = field_validator("reason", "subdomains")(no_nul)


@app.post("/api/submissions/{sid}/stages/{stage}/decision", dependencies=editor)
def decide(sid: str, stage: str, d: Decision, session: Session = Depends(get_session)):
    """scope/plagiarism: approve = confirm the flag (desk reject), override = continue.
    classification/reviewers: approve = accept (optionally edited) and continue."""
    sub = get(session, sid, lock=True)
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
    labels = list(dict.fromkeys(x.strip() for x in d.subdomains or [] if x.strip()))
    if stage == "classification" and d.action == "approve":
        if d.subdomains is not None and not labels:
            raise HTTPException(422, "At least one subdomain is required")
        # Validate what will actually be saved: the stored labels when the request names none.
        effective = labels or list(sub.get("labels", {}).get("subdomains") or [])
        unknown = [x for x in effective if x not in taxonomy.subdomains()]
        if unknown:
            raise HTTPException(422, f"Not in the subdomain list: {', '.join(unknown)}")
        if not effective:
            raise HTTPException(422, "The model was not confident: choose the subdomain yourself")

    pipeline.audit(sub, "Editor", f"{stage}: {d.action}", reason)
    if d.action == "rerun":
        pipeline.advance(sub, stage)
    elif flag_gate:
        if d.action == "approve":
            sub["state"] = "DESK_REJECTED"
        else:
            pipeline.advance(sub, pipeline.STAGES[pipeline.STAGES.index(stage) + 1])
    elif stage == "classification":
        # The model's own guess, even when it was too unsure to fill the labels in.
        suggested = list(sub["labels"].get("suggested") or sub["labels"]["subdomains"])
        final = labels or list(sub["labels"]["subdomains"])
        if sub["labels"].get("needsManual"):
            pipeline.audit(sub, "Editor", "labels assigned by hand", ", ".join(final))
        elif final != suggested:
            pipeline.audit(sub, "Editor", "labels corrected", f"{', '.join(suggested)} -> {', '.join(final)}")
        sub["labels"]["subdomains"] = final
        sub["labels"]["needsManual"] = False
        # Training data: the editor's labels beside the model's, whether or not they differ.
        run = next(r for r in reversed(sub["runs"]) if r["stage"] == "classification")
        session.add(CorrectionLabel(
            submission_id=sid, file_id=sub.row.files[-1].id, field="subdomains", ai_value=suggested,
            human_value=final, model_version=run["modelVersion"], created_at=datetime.now(timezone.utc)))
        pipeline.advance(sub, "reviewers")
    else:
        sub["shortlist"] = chosen
        sub["state"] = "IN_REVIEW"
        # A reviewer who declined earlier can be chosen again; the audit log keeps the history.
        sub["assignments"] = [a for a in sub["assignments"] if a["reviewerId"] not in wanted]
        for _ in range(min(2, len(chosen))):
            pipeline.invite_next(sub)
    commit(session, sub)
    return sub


class Response(BaseModel):
    status: Literal["accepted", "declined", "completed"]


class ReviewerResponse(BaseModel):
    """Reviewers in the portal complete a review by submitting a report, not with a status."""
    status: Literal["accepted", "declined"]


MAX_COMMENTS = 20_000


class Report(BaseModel):
    recommendation: Literal["accept", "minor_revision", "major_revision", "reject"]
    commentsToAuthor: str = Field(max_length=MAX_COMMENTS)
    commentsToEditor: str = Field("", max_length=MAX_COMMENTS)

    _clean = field_validator("commentsToAuthor", "commentsToEditor")(no_nul)


def apply_response(sub: dict, reviewer_id: str, status: str, simulated: bool,
                   report: Optional[dict] = None) -> dict:
    a = next((a for a in sub["assignments"] if a["reviewerId"] == reviewer_id), None)
    allowed = {"invited": ("accepted", "declined"), "accepted": ("completed",)}
    if sub["state"] != "IN_REVIEW" or not a or status not in allowed.get(a["status"], ()):
        raise HTTPException(409, "That response is not valid now")
    a["status"] = status
    if report:
        a["report"] = report
    note = (" (simulated, no report)" if status == "completed" else " (simulated)") if simulated else ""
    detail = f"recommends {report['recommendation'].replace('_', ' ')}" if report else ""
    pipeline.audit(sub, a["name"], f"review {status}{note}", detail)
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
def reviewer_response(sid: str, reviewer_id: str, r: Response, session: Session = Depends(get_session)):
    """Lets the editor simulate a reviewer who has no portal account."""
    sub = apply_response(get(session, sid, lock=True), reviewer_id, r.status, simulated=True)
    commit(session, sub)
    return sub


def sent_file(sub: store.Record, rid: str):
    """The version this reviewer was invited to review."""
    row = next(a for a in sub.row.assignments if a.reviewer_id == rid)
    return next((f for f in sub.row.files if f.id == row.file_id), None)


def reviewer_view(sub: store.Record, rid: str) -> dict:
    """Double-blind: the manuscript and this reviewer's own status and report only.
    No file name: authors often put their own name in it."""
    mine = next(a for a in sub["assignments"] if a["reviewerId"] == rid)
    sent = sent_file(sub, rid)
    view = {"id": sub["id"], "title": sub["title"], "abstract": sub["abstract"],
            "keywords": sub.get("keywords", []), "hasPdf": bool(sent and sent.storage_key),
            "createdAt": sub["createdAt"], "subdomains": sub.get("labels", {}).get("subdomains", []),
            "status": mine["status"], "open": sub["state"] == "IN_REVIEW"}
    if mine.get("report"):
        view["report"] = mine["report"]
    return view


@app.get("/api/reviewer/assignments")
def my_assignments(user: dict = Depends(auth.require("reviewer")), session: Session = Depends(get_session)):
    rid = user.get("reviewerId")
    if not rid:  # a reviewer account not linked to the pool has nothing assigned
        return []
    return [reviewer_view(s, rid) for s in store.load_all(session, reviewer_id=rid)]


def my_assignment(session: Session, sid: str, user: dict, lock: bool = False) -> store.Record:
    rid = user.get("reviewerId")
    sub = store.load(session, sid, lock=lock)
    if not sub or not any(a["reviewerId"] == rid for a in sub["assignments"]):
        raise HTTPException(404, "Assignment not found")
    return sub


@app.post("/api/reviewer/assignments/{sid}")
def respond_as_reviewer(sid: str, r: ReviewerResponse, user: dict = Depends(auth.require("reviewer")),
                        session: Session = Depends(get_session)):
    sub = my_assignment(session, sid, user, lock=True)
    apply_response(sub, user["reviewerId"], r.status, simulated=False)
    commit(session, sub)
    return reviewer_view(sub, user["reviewerId"])


@app.post("/api/reviewer/assignments/{sid}/report")
def submit_report(sid: str, r: Report, user: dict = Depends(auth.require("reviewer")),
                  session: Session = Depends(get_session)):
    """Completes the review. A report is written once; a second one is refused."""
    if not r.commentsToAuthor.strip():
        raise HTTPException(422, "Comments to the author are required")
    sub = my_assignment(session, sid, user, lock=True)
    report = {"recommendation": r.recommendation, "commentsToAuthor": r.commentsToAuthor.strip(),
              "commentsToEditor": r.commentsToEditor.strip(), "submittedAt": pipeline.now()}
    apply_response(sub, user["reviewerId"], "completed", simulated=False, report=report)
    commit(session, sub)
    return reviewer_view(sub, user["reviewerId"])


@app.get("/api/reviewer/assignments/{sid}/manuscript")
def reviewer_pdf(sid: str, user: dict = Depends(auth.require("reviewer")),
                 session: Session = Depends(get_session)):
    """Only once the reviewer has accepted, and only the version they were sent."""
    sub = my_assignment(session, sid, user)
    mine = next(a for a in sub["assignments"] if a["reviewerId"] == user["reviewerId"])
    if mine["status"] not in ("accepted", "completed"):
        raise HTTPException(403, "Accept the invitation to read the manuscript")
    return pdf(sent_file(sub, user["reviewerId"]), sid)


class Final(BaseModel):
    decision: Literal["accept", "revise", "reject"]
    reason: str

    _clean = field_validator("reason")(no_nul)


@app.post("/api/submissions/{sid}/final-decision", dependencies=editor)
def final_decision(sid: str, f: Final, session: Session = Depends(get_session)):
    sub = get(session, sid, lock=True)
    if sub["state"] != "AWAITING_DECISION":
        raise HTTPException(409, "Reviews are not complete")
    if not f.reason.strip():
        raise HTTPException(422, "A reason is required")
    sub["state"], sub["decision"] = "DECIDED", f.decision
    pipeline.audit(sub, "Editor", f"final decision: {f.decision}", f.reason.strip())
    commit(session, sub)
    return sub
