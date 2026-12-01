"""Database models and session handling (SQLAlchemy 2.x).

Works on SQLite (default) and PostgreSQL/Supabase (set DATABASE_URL).
Project data (projects/tasks/dependencies) is kept strictly separate from
AI output (source_items/change_proposals/proposed_changes).
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, CheckConstraint, create_engine, event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from core import config


def utcnow() -> datetime:
    return datetime.utcnow().replace(microsecond=0)


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------- project data
class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    color: Mapped[str] = mapped_column(String(9), default="#2563eb")
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="active")
    tasks: Mapped[list["Task"]] = relationship(back_populates="project", cascade="all, delete-orphan")


TASK_STATUSES = ["not_started", "in_progress", "blocked", "done"]
PRIORITIES = ["low", "medium", "high"]
PLAN_STATES = ["planned", "fixed"]  # planned = dashed (baseline), fixed = confirmed (solid)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("progress >= 0 AND progress <= 100", name="ck_task_progress"),
        CheckConstraint("due_date IS NULL OR start_date IS NULL OR due_date >= start_date", name="ck_task_dates"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    code: Mapped[str] = mapped_column(String(20), unique=True)  # stable human ID, e.g. EHR-03
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="not_started")
    plan_state: Mapped[str] = mapped_column(String(10), default="planned")
    is_milestone: Mapped[bool] = mapped_column(Boolean, default=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    due_date: Mapped[Optional[date]] = mapped_column(Date)
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    assignee: Mapped[str] = mapped_column(String(120), default="")
    assignee_email: Mapped[str] = mapped_column(String(200), default="")
    company: Mapped[str] = mapped_column(String(120), default="Internal")  # internal team or external vendor
    location: Mapped[str] = mapped_column(String(120), default="Group")  # Group / region / hospital
    effort_days: Mapped[Optional[float]] = mapped_column(Float)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(200), default="baseline")
    version: Mapped[int] = mapped_column(Integer, default=1)  # bumped on every applied change (stale check)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    project: Mapped[Project] = relationship(back_populates="tasks")


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (UniqueConstraint("task_id", "depends_on_id", name="uq_dep"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))        # successor
    depends_on_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))  # predecessor
    dep_type: Mapped[str] = mapped_column(String(4), default="FS")      # finish-to-start


class Assignment(Base):
    """Resource (person or vendor) working on a task - one task can have many resources."""
    __tablename__ = "assignments"
    __table_args__ = (UniqueConstraint("task_id", "resource", name="uq_assignment"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    resource: Mapped[str] = mapped_column(String(160))
    resource_group: Mapped[str] = mapped_column(String(60), default="")  # Operativi/Collaboratori/Management/Fornitori


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class SalEntry(Base):
    """SAL (stato avanzamento lavori) - progress-meeting notes per activity."""
    __tablename__ = "sal_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    task_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tasks.id"))
    meeting_date: Mapped[date] = mapped_column(Date)
    company: Mapped[str] = mapped_column(String(120), default="")
    note: Mapped[str] = mapped_column(Text)
    source_item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("source_items.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- ingestion + AI
class SourceItem(Base):
    __tablename__ = "source_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(20))  # email, teams, text, pdf, docx, audio, outlook...
    source_ref: Mapped[str] = mapped_column(String(300), default="")  # file name / message id / link
    sender: Mapped[str] = mapped_column(String(200), default="")
    subject: Mapped[str] = mapped_column(String(300), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)  # dedupe
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id"))
    status: Mapped[str] = mapped_column(String(20), default="new")  # new, analyzed, failed
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


PROPOSAL_STATUSES = ["pending", "partially_approved", "approved", "rejected", "applied", "failed"]


class ChangeProposal(Base):
    __tablename__ = "change_proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_item_id: Mapped[int] = mapped_column(ForeignKey("source_items.id"))
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id"))
    summary: Mapped[str] = mapped_column(Text, default="")
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)  # full validated AI output
    model: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(24), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    changes: Mapped[list["ProposedChange"]] = relationship(back_populates="proposal", cascade="all, delete-orphan")


class ProposedChange(Base):
    __tablename__ = "proposed_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("change_proposals.id"))
    op: Mapped[str] = mapped_column(String(30))  # update_task, create_task, add_dependency, add_sal_entry
    task_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tasks.id"))
    field: Mapped[str] = mapped_column(String(40), default="")
    old_value: Mapped[Optional[str]] = mapped_column(Text)
    new_value: Mapped[Optional[str]] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    is_inference: Mapped[bool] = mapped_column(Boolean, default=False)
    task_version: Mapped[Optional[int]] = mapped_column(Integer)  # task.version when proposed
    decision: Mapped[str] = mapped_column(String(12), default="pending")  # pending/approved/rejected/applied/failed
    error: Mapped[str] = mapped_column(Text, default="")
    proposal: Mapped[ChangeProposal] = relationship(back_populates="changes")


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("change_proposals.id"))
    reviewer: Mapped[str] = mapped_column(String(120))
    decision: Mapped[str] = mapped_column(String(24))
    approved_change_ids: Mapped[list] = mapped_column(JSON, default=list)
    rejected_change_ids: Mapped[list] = mapped_column(JSON, default=list)
    comment: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(String(30))
    task_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tasks.id"))
    field: Mapped[str] = mapped_column(String(40), default="")
    old_value: Mapped[Optional[str]] = mapped_column(Text)
    new_value: Mapped[Optional[str]] = mapped_column(Text)
    proposal_id: Mapped[Optional[int]] = mapped_column(ForeignKey("change_proposals.id"))
    change_id: Mapped[Optional[int]] = mapped_column(ForeignKey("proposed_changes.id"))
    source_item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("source_items.id"))
    actor: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(12), default="applied")  # applied / failed / rejected
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- engine / session
def _make_engine():
    url = config.DATABASE_URL
    if url.startswith("sqlite"):
        Path(url.replace("sqlite:///", "")).parent.mkdir(parents=True, exist_ok=True)
        eng = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
        return eng
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return create_engine(url, pool_pre_ping=True)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)


@contextmanager
def session_scope():
    """Transaction scope: commit on success, rollback on any error."""
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
