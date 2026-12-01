"""Read-side data access used by the UI (returns plain dicts / DataFrames)."""
from __future__ import annotations

from datetime import date

import pandas as pd
from sqlalchemy import select

from core.db import (AuditLog, ChangeProposal, Project, SalEntry, SessionLocal, Task, TaskDependency)


def list_projects() -> list[dict]:
    with SessionLocal() as s:
        return [dict(id=p.id, code=p.code, name=p.name, description=p.description, color=p.color,
                     start_date=p.start_date, end_date=p.end_date, status=p.status)
                for p in s.scalars(select(Project).order_by(Project.code))]


TASK_COLS = ["id", "code", "project_id", "project", "title", "status", "plan_state", "is_milestone",
             "start_date", "due_date", "priority", "assignee", "assignee_email", "company", "location",
             "effort_days", "progress", "notes", "source", "version", "updated_at"]


def tasks_df(project_ids: list[int] | None = None) -> pd.DataFrame:
    with SessionLocal() as s:
        q = select(Task, Project.code).join(Project)
        if project_ids:
            q = q.where(Task.project_id.in_(project_ids))
        rows = []
        for t, pcode in s.execute(q.order_by(Task.code)):
            d = {c: getattr(t, c) for c in TASK_COLS if c != "project"}
            d["project"] = pcode
            rows.append(d)
    df = pd.DataFrame(rows, columns=TASK_COLS)
    return df


def dependencies_df() -> pd.DataFrame:
    with SessionLocal() as s:
        codes = {t.id: t.code for t in s.scalars(select(Task))}
        rows = [dict(task=codes.get(d.task_id), depends_on=codes.get(d.depends_on_id), type=d.dep_type,
                     task_id=d.task_id, depends_on_id=d.depends_on_id)
                for d in s.scalars(select(TaskDependency))]
    return pd.DataFrame(rows, columns=["task", "depends_on", "type", "task_id", "depends_on_id"])


def assignments_df() -> pd.DataFrame:
    from core.db import Assignment
    with SessionLocal() as s:
        rows = [dict(task_id=a.task_id, resource=a.resource, resource_group=a.resource_group)
                for a in s.scalars(select(Assignment))]
    return pd.DataFrame(rows, columns=["task_id", "resource", "resource_group"])


def resource_order() -> list[tuple[str, str]]:
    from core.clock import get_setting
    raw = get_setting("resource_order")
    return [tuple(x.split("::", 1)) for x in raw.split("|") if "::" in x]


def sal_df(project_ids: list[int] | None = None) -> pd.DataFrame:
    with SessionLocal() as s:
        codes = {t.id: t.code for t in s.scalars(select(Task))}
        q = select(SalEntry)
        if project_ids:
            q = q.where(SalEntry.project_id.in_(project_ids))
        rows = [dict(date=e.meeting_date, task=codes.get(e.task_id, ""), company=e.company, note=e.note)
                for e in s.scalars(q.order_by(SalEntry.meeting_date.desc()))]
    return pd.DataFrame(rows, columns=["date", "task", "company", "note"])


def kpis(project_ids: list[int] | None = None, today: date | None = None) -> dict:
    today = today or date.today()
    df = tasks_df(project_ids)
    with SessionLocal() as s:
        pending = s.query(ChangeProposal).filter(ChangeProposal.status == "pending").count()
        applied = s.query(AuditLog).filter(AuditLog.status == "applied").count()
    if df.empty:
        return dict(total=0, progress=0, by_status={}, overdue=0, pending=pending, applied=applied)
    weights = df["effort_days"].fillna(1).clip(lower=1)
    overall = float((df["progress"] * weights).sum() / weights.sum())
    overdue = df[(df["due_date"] < today) & (df["status"] != "done")]
    return dict(total=len(df), progress=round(overall), by_status=df["status"].value_counts().to_dict(),
                overdue=len(overdue), pending=pending, applied=applied)


def recent_changes(limit: int = 8) -> pd.DataFrame:
    with SessionLocal() as s:
        codes = {t.id: t.code for t in s.scalars(select(Task))}
        rows = [dict(when=l.created_at, task=codes.get(l.task_id, ""), action=l.action, field=l.field,
                     old=l.old_value, new=l.new_value, by=l.actor)
                for l in s.scalars(select(AuditLog).where(AuditLog.status == "applied")
                                   .order_by(AuditLog.id.desc()).limit(limit))]
    return pd.DataFrame(rows, columns=["when", "task", "action", "field", "old", "new", "by"])
