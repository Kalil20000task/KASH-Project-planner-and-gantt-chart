"""Validate and apply human-approved changes. This is the ONLY code path that modifies project data
based on proposals. Everything runs in one transaction: if any approved change fails, nothing is applied."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from core.db import (Approval, Assignment, AuditLog, ChangeProposal, Project, ProposedChange, SalEntry, Task,
                     TaskDependency, session_scope)
from core.proposals import UPDATABLE_FIELDS, current_value

ENUMS = {"status": ["not_started", "in_progress", "blocked", "done"], "priority": ["low", "medium", "high"],
         "plan_state": ["planned", "fixed"]}


class ValidationError(Exception):
    pass


def _parse_value(field: str, raw: str | None):
    if raw is None or str(raw).strip() == "":
        if field in ("notes", "assignee", "resources"):
            return ""
        raise ValidationError(f"{field}: empty value")
    raw = str(raw).strip()
    if field in ("start_date", "due_date"):
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            raise ValidationError(f"{field}: '{raw}' is not a valid date (yyyy-mm-dd)")
    if field == "progress":
        try:
            v = int(float(raw))
        except ValueError:
            raise ValidationError(f"progress: '{raw}' is not a number")
        if not 0 <= v <= 100:
            raise ValidationError("progress must be between 0 and 100")
        return v
    if field == "is_milestone":
        return raw.lower() in ("true", "1", "yes", "si", "sì")
    if field in ENUMS and raw not in ENUMS[field]:
        raise ValidationError(f"{field}: '{raw}' not in {ENUMS[field]}")
    return raw


def _set_resources(s, task: Task, names: list[str], groups: dict[str, str]) -> None:
    existing = {a.resource: a for a in s.scalars(select(Assignment).where(Assignment.task_id == task.id))}
    for name, a in existing.items():
        if name not in names:
            s.delete(a)
    for name in names:
        if name not in existing:
            s.add(Assignment(task_id=task.id, resource=name, resource_group=groups.get(name, "")))


def _has_cycle(s) -> bool:
    edges: dict[int, list[int]] = {}
    for d in s.scalars(select(TaskDependency)):
        edges.setdefault(d.depends_on_id, []).append(d.task_id)
    state: dict[int, int] = {}

    def visit(n):
        state[n] = 1
        for m in edges.get(n, []):
            if state.get(m) == 1 or (m not in state and visit(m)):
                return True
        state[n] = 2
        return False
    return any(n not in state and visit(n) for n in list(edges))


def apply_decision(proposal_id: int, approved_ids: list[int], reviewer: str,
                   edited_values: dict[int, str] | None = None, comment: str = "") -> dict:
    """Approve the given change ids (others in the proposal are rejected) and apply them atomically.
    Returns {"applied": n, "rejected": n} or raises ValidationError (then nothing is changed)."""
    edited_values = edited_values or {}
    now = datetime.utcnow().replace(microsecond=0)
    errors: list[str] = []
    with session_scope() as s:
        p = s.get(ChangeProposal, proposal_id)
        if p is None or p.status not in ("pending", "partially_approved"):
            raise ValidationError("Proposal not found or already decided.")
        groups = {a.resource: a.resource_group for a in s.scalars(select(Assignment))}
        projects = {pr.code: pr for pr in s.scalars(select(Project))}
        pending = [c for c in p.changes if c.decision == "pending"]
        approved = [c for c in pending if c.id in approved_ids]
        rejected = [c for c in pending if c.id not in approved_ids]

        s.autoflush = False  # stage everything, validate, then write once
        for c in approved:
            try:
                if c.id in edited_values and edited_values[c.id] != c.new_value:
                    c.new_value = edited_values[c.id]
                    c.reason = (c.reason + " [edited by reviewer]").strip()
                if c.op == "update_task":
                    t = s.get(Task, c.task_id) if c.task_id else None
                    if t is None:
                        raise ValidationError("task does not exist")
                    if c.field not in UPDATABLE_FIELDS:
                        raise ValidationError(f"field '{c.field}' cannot be changed")
                    if c.task_version is not None and t.version != c.task_version and \
                            current_value(s, t, c.field) != (c.old_value or ""):
                        raise ValidationError(f"stale: {t.code}.{c.field} changed since the proposal was made "
                                              f"(now '{current_value(s, t, c.field)}')")
                    value = _parse_value(c.field, c.new_value)
                    old = current_value(s, t, c.field)
                    if c.field == "resources":
                        names = [n.strip() for n in str(value).split(";") if n.strip()]
                        _set_resources(s, t, names, groups)
                    else:
                        setattr(t, c.field, value)
                        if c.field == "assignee":
                            pass
                    t.version += 1
                    t.updated_at = now
                    t.source = f"proposal #{p.id}"
                    s.add(AuditLog(action="update_task", task_id=t.id, field=c.field, old_value=old,
                                   new_value=current_value(s, t, c.field) if c.field != "resources" else str(value),
                                   proposal_id=p.id, change_id=c.id, source_item_id=p.source_item_id, actor=reviewer))
                elif c.op == "create_task":
                    d = c.payload or {}
                    proj = projects.get(d.get("project_code", ""))
                    if proj is None:
                        raise ValidationError(f"unknown project '{d.get('project_code')}'")
                    if not d.get("title"):
                        raise ValidationError("new task has no title")
                    start = _parse_value("start_date", d.get("start_date")) if d.get("start_date") else None
                    due = _parse_value("due_date", d.get("due_date")) if d.get("due_date") else start
                    if start is None and due is None:
                        raise ValidationError("new task has no dates - set them before approving")
                    start = start or due
                    n = 1 + max([int(t.code.split("-")[-1]) for t in s.scalars(select(Task).where(
                        Task.project_id == proj.id)) if t.code.split("-")[-1].isdigit()] or [0])
                    res = [r[1] if isinstance(r, (list, tuple)) else r for r in d.get("resources", [])]
                    people = [r for r in res if groups.get(r) != "Fornitori"]
                    vendors = [r for r in res if groups.get(r) == "Fornitori"]
                    t = Task(project_id=proj.id, code=f"{proj.code}-{n:02d}", title=d["title"][:200],
                             start_date=start, due_date=due, plan_state=d.get("plan_state", "planned"),
                             is_milestone=bool(d.get("is_milestone")), assignee=(people or vendors or [""])[0],
                             company=vendors[0] if vendors else "Internal", source=f"proposal #{p.id}",
                             effort_days=float((due - start).days + 1))
                    s.add(t)
                    s.flush()
                    for r in dict.fromkeys(res):
                        s.add(Assignment(task_id=t.id, resource=r, resource_group=groups.get(r, "")))
                    c.task_id = t.id
                    s.add(AuditLog(action="create_task", task_id=t.id, field="", old_value=None,
                                   new_value=f"{t.code} {t.title} {start}→{due}", proposal_id=p.id, change_id=c.id,
                                   source_item_id=p.source_item_id, actor=reviewer))
                elif c.op == "add_sal_entry":
                    d = c.payload or {}
                    t = s.get(Task, c.task_id) if c.task_id else None
                    md = _parse_value("start_date", d.get("meeting_date")) if d.get("meeting_date") else now.date()
                    pid = t.project_id if t else (p.project_id or next(iter(projects.values())).id)
                    s.add(SalEntry(project_id=pid, task_id=t.id if t else None, meeting_date=md,
                                   company=d.get("company", ""), note=d.get("note", ""),
                                   source_item_id=p.source_item_id))
                    s.add(AuditLog(action="add_sal_entry", task_id=t.id if t else None, new_value=d.get("note", ""),
                                   proposal_id=p.id, change_id=c.id, source_item_id=p.source_item_id, actor=reviewer))
                else:
                    raise ValidationError(f"unknown operation '{c.op}'")
                c.decision = "applied"
            except ValidationError as e:
                errors.append(f"change #{c.id} ({c.op} {c.field}): {e}")

        # cross-checks after all changes are staged (before anything is written)
        for t in [o for o in list(s.dirty) + list(s.new) if isinstance(o, Task)]:
            if t.start_date and t.due_date and t.due_date < t.start_date:
                errors.append(f"{t.code}: end date {t.due_date} would be before start date {t.start_date}")
        if errors:
            raise ValidationError("Nothing was applied:\n- " + "\n- ".join(errors))
        try:
            s.flush()
        except IntegrityError as e:
            raise ValidationError(f"Nothing was applied: database constraint failed ({e.orig})")
        if _has_cycle(s):
            raise ValidationError("Nothing was applied: dependency cycle detected")

        for c in rejected:
            c.decision = "rejected"
            s.add(AuditLog(action=c.op, task_id=c.task_id, field=c.field, old_value=c.old_value,
                           new_value=c.new_value, proposal_id=p.id, change_id=c.id, source_item_id=p.source_item_id,
                           actor=reviewer, status="rejected"))
        p.status = ("applied" if approved and not rejected else "rejected" if not approved else "partially_approved")
        s.add(Approval(proposal_id=p.id, reviewer=reviewer, decision=p.status,
                       approved_change_ids=[c.id for c in approved], rejected_change_ids=[c.id for c in rejected],
                       comment=comment, decided_at=now))
        return {"applied": len(approved), "rejected": len(rejected), "status": p.status}


def reject_proposal(proposal_id: int, reviewer: str, comment: str = "") -> dict:
    return apply_decision(proposal_id, [], reviewer, comment=comment)


def record_failure(proposal_id: int, message: str, reviewer: str) -> None:
    """Log a failed apply attempt in the audit history (the data itself was rolled back)."""
    with session_scope() as s:
        s.add(AuditLog(action="apply_failed", proposal_id=proposal_id, actor=reviewer, status="failed",
                       detail=message[:4000]))
