"""Compare an updated Gantt workbook (e.g. 'demo_update_10.11.xlsx') with the current plan and turn the
differences into proposed changes. Deterministic - no AI needed for structured Gantt updates."""
from __future__ import annotations

import io
import tempfile
from pathlib import Path

from sqlalchemy import select

from core.db import Assignment, Project, SessionLocal, Task
from core.excel_gantt import merge_segments, parse_workbook


def is_gantt_workbook(data: bytes) -> bool:
    try:
        g = _parse(data)
        return bool(g.bars and g.projects)
    except Exception:
        return False


def _parse(data: bytes):
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        return parse_workbook(path)
    finally:
        Path(path).unlink(missing_ok=True)


def _norm(s: str) -> str:
    return " ".join(s.lower().replace("’", "'").split())


def diff_workbook(data: bytes, filename: str) -> tuple[str, list[dict], dict]:
    g = _parse(data)
    acts = merge_segments(g.bars)
    with SessionLocal() as s:
        projects = list(s.scalars(select(Project)))
        proj_by_name = {_norm(p.name): p for p in projects}
        tasks = list(s.scalars(select(Task)))
        by_key = {(t.project_id, _norm(t.title)): t for t in tasks}
        res: dict[int, set[str]] = {}
        for a in s.scalars(select(Assignment)):
            res.setdefault(a.task_id, set()).add(a.resource)

    changes: list[dict] = []
    seen: set[int] = set()
    unknown_projects = []
    ev = f"{filename}"
    for a in sorted(acts, key=lambda a: (a["start"], a["label"])):
        pname = g.projects[a["project_key"]]["name"]
        proj = proj_by_name.get(_norm(pname))
        if not proj:
            unknown_projects.append(pname)
            continue
        resources = [r for _, r in a["resources"]]
        t = by_key.get((proj.id, _norm(a["label"])))
        if t is None:
            changes.append(dict(
                op="create_task", task_code=None, field="", new_value=None,
                payload=dict(project_code=proj.code, title=a["label"], start_date=a["start"].isoformat(),
                             due_date=a["end"].isoformat(), plan_state=a["plan_state"],
                             is_milestone=a["is_milestone"], resources=a["resources"]),
                reason=f"New {'meeting/milestone' if a['is_milestone'] else 'activity'} in the updated plan",
                evidence=f"{ev}: '{a['label']}' {a['start']:%d/%m}–{a['end']:%d/%m} ({', '.join(resources)})",
                confidence=1.0, is_inference=False))
            continue
        seen.add(t.id)
        for field, new, old in (("start_date", a["start"], t.start_date), ("due_date", a["end"], t.due_date)):
            if new != old:
                changes.append(dict(op="update_task", task_code=t.code, field=field, new_value=new.isoformat(),
                                    reason=f"{'Start' if field == 'start_date' else 'End'} date moved in updated plan",
                                    evidence=f"{ev}: '{t.title}' now {a['start']:%d/%m}–{a['end']:%d/%m}",
                                    confidence=1.0, is_inference=False))
        if a["plan_state"] != t.plan_state:
            changes.append(dict(op="update_task", task_code=t.code, field="plan_state", new_value=a["plan_state"],
                                reason="Activity confirmed (solid border)" if a["plan_state"] == "fixed"
                                else "Activity back to planned (dashed border)",
                                evidence=f"{ev}: border style of '{t.title}'", confidence=1.0, is_inference=False))
        new_res = "; ".join(sorted(set(resources)))
        if new_res != "; ".join(sorted(res.get(t.id, set()))):
            changes.append(dict(op="update_task", task_code=t.code, field="resources", new_value=new_res,
                                reason="Resources assigned to the activity changed",
                                evidence=f"{ev}: rows containing '{t.title}'", confidence=1.0, is_inference=False))
    missing = [t for t in tasks if t.id not in seen and _norm(t.title) not in {_norm(a["label"]) for a in acts}]
    conflicts = [f"{t.code} '{t.title}' is in the current plan but not in {filename} - not removed automatically."
                 for t in missing]
    if unknown_projects:
        conflicts.append(f"Unknown project(s) in file: {', '.join(sorted(set(unknown_projects)))}")
    n_new = sum(c["op"] == "create_task" for c in changes)
    n_fix = sum(c.get("field") == "plan_state" for c in changes)
    summary = (f"Gantt update '{filename}' (status at {g.today:%d/%m/%Y}): {len(changes)} changes - "
               f"{n_new} new activities/meetings, {n_fix} confirmations, "
               f"{len(changes) - n_new - n_fix} date/resource changes." if g.today else
               f"Gantt update '{filename}': {len(changes)} changes.")
    analysis = dict(kind="excel_gantt_diff", file_date=g.today.isoformat() if g.today else None,
                    conflicts=conflicts, questions=[], decisions=[])
    return summary, changes, analysis
