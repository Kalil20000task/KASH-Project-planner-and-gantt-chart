"""Create change proposals. A proposal is only a suggestion - it never touches project tables.

Change dict format (shared by the Excel comparer, the AI and the mock AI):
    op:          update_task | create_task | add_sal_entry
    task_code:   existing task code (update_task / add_sal_entry) or None
    field:       for update_task, one of UPDATABLE_FIELDS
    new_value:   string (dates ISO yyyy-mm-dd, resources as "A; B")
    payload:     dict for create_task / add_sal_entry
    reason, evidence, confidence (0-1), is_inference
"""
from __future__ import annotations

from sqlalchemy import select

from core.db import Assignment, ChangeProposal, Project, ProposedChange, SourceItem, Task, session_scope

UPDATABLE_FIELDS = ["title", "start_date", "due_date", "plan_state", "status", "progress", "priority",
                    "assignee", "notes", "is_milestone", "resources"]


def current_value(s, task: Task, field: str) -> str:
    if field == "resources":
        res = s.scalars(select(Assignment.resource).where(Assignment.task_id == task.id)).all()
        return "; ".join(sorted(res))
    v = getattr(task, field)
    if v is None:
        return ""
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return str(v)


def create_proposal(source_id: int, summary: str, changes: list[dict], analysis: dict | None = None,
                    model: str = "", project_id: int | None = None) -> int:
    with session_scope() as s:
        tasks = {t.code: t for t in s.scalars(select(Task))}
        p = ChangeProposal(source_item_id=source_id, project_id=project_id, summary=summary,
                           analysis=analysis or {}, model=model, status="pending")
        s.add(p)
        s.flush()
        for c in changes:
            t = tasks.get(c.get("task_code") or "")
            old = current_value(s, t, c["field"]) if (t and c.get("op") == "update_task" and c.get("field")) else None
            if c.get("op") == "update_task" and old is not None and str(c.get("new_value")) == old:
                continue  # no-op change
            s.add(ProposedChange(
                proposal_id=p.id, op=c["op"], task_id=t.id if t else None, field=c.get("field") or "",
                old_value=old, new_value=None if c.get("new_value") is None else str(c.get("new_value")),
                payload=c.get("payload") or {}, reason=c.get("reason", ""), evidence=c.get("evidence", ""),
                confidence=float(c.get("confidence", 0.0) or 0.0), is_inference=bool(c.get("is_inference")),
                task_version=t.version if t else None,
                error="" if (t or c["op"] == "create_task") else f"Unknown task code '{c.get('task_code')}'"))
        src = s.get(SourceItem, source_id)
        if src:
            src.status = "analyzed"
        return p.id


def task_catalog(project_ids: list[int] | None = None) -> list[dict]:
    """Compact view of the plan given to the AI so it can reference stable task codes."""
    with session_scope() as s:
        projects = {p.id: p for p in s.scalars(select(Project))}
        res: dict[int, list[str]] = {}
        for a in s.scalars(select(Assignment)):
            res.setdefault(a.task_id, []).append(a.resource)
        out = []
        for t in s.scalars(select(Task).order_by(Task.code)):
            if project_ids and t.project_id not in project_ids:
                continue
            out.append(dict(code=t.code, project=projects[t.project_id].code, title=t.title,
                            start=t.start_date.isoformat() if t.start_date else None,
                            due=t.due_date.isoformat() if t.due_date else None, plan_state=t.plan_state,
                            status=t.status, progress=t.progress, milestone=t.is_milestone,
                            resources=res.get(t.id, [])))
        return out
