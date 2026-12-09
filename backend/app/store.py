"""Loads a submission as the dict the workflow and API already use, and saves changes back.

Callers that change a submission load it with lock=True and commit afterwards, so a
second request on the same paper waits and then sees the new state.
"""
import copy
from datetime import datetime
from typing import Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from . import pipeline
from .models import Assignment, AuditEvent, ManuscriptFile, ReviewReport, Reviewer, StageRun, Submission, User


class Record(dict):
    """The dict is what the API may send. Attributes are server-side only."""

    def __init__(self, row: Submission, pool: list, data: dict):
        super().__init__(data)
        self.row, self.pool = row, pool
        self.saved_runs, self.saved_audit = len(data["runs"]), len(data["audit"])

    @property
    def text(self) -> str:
        """Extracted text of the latest version, read only when a stage needs it."""
        return self.row.files[-1].text


def _when(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def reviewer_pool(session: Session) -> list[tuple]:
    rows = session.scalars(select(Reviewer).outerjoin(User, Reviewer.user_id == User.id)
                           .where(or_(Reviewer.user_id.is_(None), User.active))  # a deactivated reviewer is not offered
                           .order_by(func.length(Reviewer.id), Reviewer.id))
    return [(r.id, r.name, r.institution, r.domains, r.workload, r.cap) for r in rows]


def _record(row: Submission, pool: list) -> Record:
    latest = row.files[-1]
    data = {
        "id": row.id, "journalId": row.journal_id, "authorId": row.author_id, "institution": row.institution,
        "title": row.title, "abstract": row.abstract, "keywords": list(row.keywords),
        "fileName": latest.file_name, "fileSize": latest.size,
        "createdAt": row.created_at.isoformat(), "state": row.state,
        "runs": [{"stage": r.stage, "score": r.score, "flagged": r.flagged, "summary": r.summary,
                  "tools": r.tools, "evidence": r.evidence, "modelVersion": r.model_version,
                  "ts": r.ts.isoformat()} for r in row.runs],
        "audit": [{"ts": a.ts.isoformat(), "actor": a.actor, "event": a.event, "detail": a.detail}
                  for a in row.audit],
        "shortlist": copy.deepcopy(row.shortlist),
        "assignments": [_assignment(a) for a in row.assignments],
    }
    # Copies, so that in-place edits are noticed as changes when saved.
    if row.labels is not None:
        data["labels"] = copy.deepcopy(row.labels)
    if row.decision is not None:
        data["decision"] = row.decision
    return Record(row, pool, data)


def _assignment(a: Assignment) -> dict:
    data = {"reviewerId": a.reviewer_id, "name": a.name, "status": a.status}
    if a.report:
        r = a.report
        data["report"] = {"recommendation": r.recommendation, "commentsToAuthor": r.comments_to_author,
                          "commentsToEditor": r.comments_to_editor, "submittedAt": r.submitted_at.isoformat()}
    return data


# Workload counts reviews a reviewer has accepted and not yet completed.
WORKLOAD_CHANGE = {("invited", "accepted"): 1, ("accepted", "completed"): -1}


def _query():
    return select(Submission).options(selectinload(Submission.files), selectinload(Submission.runs),
                                      selectinload(Submission.audit), selectinload(Submission.assignments))


def load(session: Session, sid: str, lock: bool = False) -> Optional[Record]:
    query = _query().where(Submission.id == sid)
    if lock:
        query = query.with_for_update()
    row = session.scalars(query.execution_options(populate_existing=True)).first()
    return _record(row, reviewer_pool(session)) if row else None


def load_all(session: Session, author_id: Optional[str] = None, reviewer_id: Optional[str] = None) -> list[Record]:
    """Newest first, optionally only one author's papers or one reviewer's assignments."""
    query = _query().order_by(Submission.created_at.desc())
    if author_id is not None:
        query = query.where(Submission.author_id == author_id)
    if reviewer_id is not None:
        query = query.where(Submission.assignments.any(Assignment.reviewer_id == reviewer_id))
    pool = reviewer_pool(session)
    return [_record(row, pool) for row in session.scalars(query)]


def save(session: Session, sub: Record) -> None:
    """Write the dict back. Runs and audit entries are only ever added."""
    row = sub.row
    row.state, row.decision = sub["state"], sub.get("decision")
    row.labels = copy.deepcopy(sub.get("labels"))
    row.shortlist = copy.deepcopy(sub["shortlist"])
    version = row.files[-1].id

    for r in sub["runs"][sub.saved_runs:]:
        row.runs.append(StageRun(file_id=version, stage=r["stage"], score=r["score"], flagged=r["flagged"],
                                 summary=r["summary"], tools=r["tools"], evidence=r["evidence"],
                                 model_version=r["modelVersion"], ts=_when(r["ts"])))
    for a in sub["audit"][sub.saved_audit:]:
        row.audit.append(AuditEvent(ts=_when(a["ts"]), actor=a["actor"], event=a["event"], detail=a["detail"]))
    sub.saved_runs, sub.saved_audit = len(sub["runs"]), len(sub["audit"])

    wanted = {a["reviewerId"]: a["status"] for a in sub["assignments"]}
    # Drop withdrawn rows, and declined ones being invited afresh (the audit log keeps the history).
    for a in list(row.assignments):
        if a.reviewer_id not in wanted or (a.status == "declined" and wanted[a.reviewer_id] == "invited"):
            row.assignments.remove(a)
    session.flush()
    existing = {a.reviewer_id: a for a in row.assignments}
    now = _when(pipeline.now())
    for a in sub["assignments"]:
        current = existing.get(a["reviewerId"])
        if current is None:
            row.assignments.append(Assignment(reviewer_id=a["reviewerId"], file_id=version, name=a["name"],
                                              status=a["status"], invited_at=now))
        elif current.status != a["status"]:
            change = WORKLOAD_CHANGE.get((current.status, a["status"]))
            if change:
                # One statement, so two papers changing the same reviewer cannot lose an update.
                session.execute(update(Reviewer).where(Reviewer.id == current.reviewer_id)
                                .values(workload=Reviewer.workload + change))
            current.status, current.responded_at = a["status"], now
        current = current or row.assignments[-1]
        report = a.get("report")
        if report and current.report is None:
            current.report = ReviewReport(
                recommendation=report["recommendation"], comments_to_author=report["commentsToAuthor"],
                comments_to_editor=report["commentsToEditor"], submitted_at=_when(report["submittedAt"]))
    session.flush()


def create(session: Session, *, sid: str, author_id: str, institution: str, title: str, abstract: str,
           keywords: list[str], file_name: str, size: int, text: str, storage_key: Optional[str] = None,
           sha256: Optional[str] = None, created: Optional[str] = None) -> Record:
    """Add a paper with its first file version and run the stages. The caller commits."""
    when = _when(created or pipeline.now())
    row = Submission(
        id=sid, journal_id="amj", author_id=author_id, institution=institution, title=title,
        abstract=abstract, keywords=keywords, state="SUBMITTED", shortlist=[], created_at=when,
        files=[ManuscriptFile(version=1, storage_key=storage_key, file_name=file_name, size=size,
                              sha256=sha256, text=text, created_at=when)])
    session.add(row)
    session.flush()
    sub = _record(row, reviewer_pool(session))
    pipeline.audit(sub, "Author", "submitted", file_name)
    pipeline.advance(sub, "scope")
    save(session, sub)
    return sub
