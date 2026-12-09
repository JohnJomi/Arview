"""Tables. Change them only together with an Alembic migration."""
from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Timestamp = DateTime(timezone=True)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role in ('author', 'reviewer', 'admin')", name="users_role"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)  # stored in lower case
    name: Mapped[str]
    role: Mapped[str]
    institution: Mapped[str]
    joined: Mapped[date]
    password_hash: Mapped[str | None]  # scrypt; None until an invited user sets a password
    active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    failed_logins: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(Timestamp)
    reviewer: Mapped["Reviewer | None"] = relationship(back_populates="user")


class AuthToken(Base):
    """A one-time link to set a password (an invitation or a reset). Only a hash of the token is kept."""
    __tablename__ = "auth_tokens"
    __table_args__ = (CheckConstraint("purpose in ('invite', 'reset')", name="auth_tokens_purpose"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(unique=True)
    purpose: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(Timestamp)
    expires_at: Mapped[datetime] = mapped_column(Timestamp)
    used_at: Mapped[datetime | None] = mapped_column(Timestamp)


class Reviewer(Base):
    __tablename__ = "reviewers"

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), unique=True)
    name: Mapped[str]
    institution: Mapped[str]
    domains: Mapped[list] = mapped_column(JSONB)
    workload: Mapped[int]
    cap: Mapped[int]
    user: Mapped[User | None] = relationship(back_populates="reviewer")


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[str] = mapped_column(primary_key=True)
    journal_id: Mapped[str]
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    institution: Mapped[str]
    title: Mapped[str] = mapped_column(Text)
    abstract: Mapped[str] = mapped_column(Text)
    keywords: Mapped[list] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(index=True)
    decision: Mapped[str | None]
    labels: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    shortlist: Mapped[list] = mapped_column(JSONB)  # snapshot of the ranking the editor saw
    created_at: Mapped[datetime] = mapped_column(Timestamp, index=True)

    files: Mapped[list["ManuscriptFile"]] = relationship(order_by="ManuscriptFile.version")
    runs: Mapped[list["StageRun"]] = relationship(order_by="StageRun.id")
    assignments: Mapped[list["Assignment"]] = relationship(order_by="Assignment.id",
                                                          cascade="all, delete-orphan")
    audit: Mapped[list["AuditEvent"]] = relationship(order_by="AuditEvent.id")


class ManuscriptFile(Base):
    """One row per uploaded version. Rows are added, never changed."""
    __tablename__ = "manuscript_files"
    __table_args__ = (UniqueConstraint("submission_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id"))
    version: Mapped[int]
    storage_key: Mapped[str | None]  # null for demo papers, which have no PDF
    file_name: Mapped[str] = mapped_column(Text)
    size: Mapped[int]
    sha256: Mapped[str | None]
    text: Mapped[str] = mapped_column(Text, deferred=True)  # extracted text; never sent to clients
    created_at: Mapped[datetime] = mapped_column(Timestamp)


class StageRun(Base):
    __tablename__ = "stage_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id"), index=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("manuscript_files.id"))
    stage: Mapped[str]
    score: Mapped[float | None]
    flagged: Mapped[bool]
    summary: Mapped[str] = mapped_column(Text)
    tools: Mapped[list] = mapped_column(JSONB)
    evidence: Mapped[list] = mapped_column(JSONB)
    model_version: Mapped[str]
    ts: Mapped[datetime] = mapped_column(Timestamp)


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (
        UniqueConstraint("submission_id", "reviewer_id"),
        CheckConstraint("status in ('invited', 'accepted', 'declined', 'completed')",
                        name="assignments_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id"))
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("reviewers.id"), index=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("manuscript_files.id"))  # version they were sent
    name: Mapped[str]
    status: Mapped[str]
    invited_at: Mapped[datetime] = mapped_column(Timestamp)
    responded_at: Mapped[datetime | None] = mapped_column(Timestamp)
    report: Mapped["ReviewReport | None"] = relationship(cascade="all, delete-orphan", lazy="selectin")


RECOMMENDATIONS = ("accept", "minor_revision", "major_revision", "reject")


class ReviewReport(Base):
    """A reviewer's report, written once when the review is completed and never changed."""
    __tablename__ = "review_reports"
    __table_args__ = (
        CheckConstraint(f"recommendation in {RECOMMENDATIONS}", name="review_reports_recommendation"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"), unique=True)
    recommendation: Mapped[str]
    comments_to_author: Mapped[str] = mapped_column(Text)
    comments_to_editor: Mapped[str] = mapped_column(Text)  # confidential: never sent to authors
    submitted_at: Mapped[datetime] = mapped_column(Timestamp)


class CorrectionLabel(Base):
    """What an editor decided for a field, next to what the model suggested: training data (architecture §11).
    One row per acceptance, corrected or not, so the override rate can be computed. Never edited."""
    __tablename__ = "correction_labels"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id"), index=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("manuscript_files.id"))  # the version that was judged
    field: Mapped[str]  # 'subdomains' for now
    ai_value: Mapped[list] = mapped_column(JSONB)
    human_value: Mapped[list] = mapped_column(JSONB)
    model_version: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(Timestamp)


class AuditEvent(Base):
    """Append-only: a database trigger rejects update, delete and truncate."""
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id"), index=True)
    ts: Mapped[datetime] = mapped_column(Timestamp)
    actor: Mapped[str]
    event: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)
