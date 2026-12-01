"""Manual entry from the Outlook panel: the person who received the email fills / corrects the plan fields
(activity, dates, confirmed or planned, people, notes). The form becomes a normal proposal that still needs
approval in KASH -> Review changes.

form = {
  "task_code": "DTI-05" | "" (empty = new activity/meeting),
  "project_code": "DTI",            # for new items
  "title": "...", "is_milestone": bool,
  "start_date": "2026-11-10", "due_date": "2026-11-13",
  "plan_state": "planned" | "fixed",
  "status": "not_started" | "in_progress" | "blocked" | "done" | "",
  "resources": ["Marco Ferri", ...],
  "notes": "free text added to the activity notes",
  "sal_note": "progress-meeting note", "sal_date": "2026-11-10", "sal_company": "MedLink ..."
}
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from core.db import Assignment, Project, SessionLocal, Task


def plan_catalog() -> dict:
    with SessionLocal() as s:
        projects = [dict(code=p.code, name=p.name) for p in s.scalars(select(Project).order_by(Project.code))]
        pcode = {p.id: p.code for p in s.scalars(select(Project))}
        res: dict[int, list[str]] = {}
        groups: dict[str, str] = {}
        for a in s.scalars(select(Assignment)):
            res.setdefault(a.task_id, []).append(a.resource)
            groups.setdefault(a.resource, a.resource_group)
        tasks = [dict(code=t.code, project=pcode.get(t.project_id, ""), title=t.title,
                      start=t.start_date.isoformat() if t.start_date else "",
                      due=t.due_date.isoformat() if t.due_date else "", plan_state=t.plan_state, status=t.status,
                      is_milestone=t.is_milestone, notes=t.notes or "", resources=sorted(res.get(t.id, [])))
                 for t in s.scalars(select(Task).order_by(Task.code))]
    order = ["Operativi", "Collaboratori", "Management", "Fornitori"]
    resources = sorted(({"name": n, "group": g} for n, g in groups.items()),
                       key=lambda r: (order.index(r["group"]) if r["group"] in order else 9, r["name"]))
    return dict(projects=projects, tasks=tasks, resources=resources)


def _d(v) -> str:
    v = (v or "").strip()
    if not v:
        return ""
    try:
        return date.fromisoformat(v[:10]).isoformat()
    except ValueError:
        raise ValueError(f"'{v}' is not a valid date")


def form_to_changes(form: dict, *, who: str, subject: str) -> tuple[str, list[dict]]:
    ev = f"Entered by {who or 'the recipient'} in Outlook (email: '{subject}')"
    start, due = _d(form.get("start_date")), _d(form.get("due_date"))
    if start and due and due < start:
        raise ValueError("End date is before start date")
    resources = [r.strip() for r in form.get("resources") or [] if r and r.strip()]
    changes: list[dict] = []
    code = (form.get("task_code") or "").strip()
    with SessionLocal() as s:
        groups = {a.resource: a.resource_group for a in s.scalars(select(Assignment))}
        t = s.scalar(select(Task).where(Task.code == code)) if code else None
        if code and t is None:
            raise ValueError(f"Activity {code} not found")
        cur_res = sorted(s.scalars(select(Assignment.resource).where(Assignment.task_id == t.id)).all()) if t else []

    def upd(field, new, reason):
        changes.append(dict(op="update_task", task_code=code, field=field, new_value=new, reason=reason,
                            evidence=ev, confidence=1.0, is_inference=False))

    if t is not None:
        if start and start != (t.start_date.isoformat() if t.start_date else ""):
            upd("start_date", start, "Start date set by the recipient")
        if due and due != (t.due_date.isoformat() if t.due_date else ""):
            upd("due_date", due, "End date set by the recipient")
        if form.get("plan_state") in ("planned", "fixed") and form["plan_state"] != t.plan_state:
            upd("plan_state", form["plan_state"], "Confirmed by the recipient" if form["plan_state"] == "fixed"
                else "Set back to planned by the recipient")
        if form.get("status") and form["status"] != t.status:
            upd("status", form["status"], "Status set by the recipient")
        if form.get("title") and form["title"].strip() and form["title"].strip() != t.title:
            upd("title", form["title"].strip(), "Title corrected by the recipient")
        if resources and sorted(resources) != cur_res:
            upd("resources", "; ".join(sorted(resources)), "People assigned by the recipient")
        if (form.get("notes") or "").strip():
            stamp = date.today().strftime("%d/%m")
            new_notes = ((t.notes + "\n") if t.notes else "") + f"[{stamp}] {form['notes'].strip()}"
            upd("notes", new_notes, "Note added by the recipient")
        target = f"{t.code} {t.title}"
    else:
        title = (form.get("title") or "").strip()
        if not title:
            raise ValueError("A title is needed for a new activity / meeting")
        if not form.get("project_code"):
            raise ValueError("Choose the project for the new activity / meeting")
        if not (start or due):
            raise ValueError("Set at least one date for the new activity / meeting")
        changes.append(dict(op="create_task", task_code=None, field="", new_value=None, payload=dict(
            project_code=form["project_code"], title=title, start_date=start or due, due_date=due or start,
            plan_state=form.get("plan_state") or "planned", is_milestone=bool(form.get("is_milestone")),
            resources=[[groups.get(r, ""), r] for r in resources]),
            reason="New activity / meeting entered by the recipient", evidence=ev, confidence=1.0, is_inference=False))
        target = f"new: {title}"
    if (form.get("sal_note") or "").strip():
        changes.append(dict(op="add_sal_entry", task_code=code or None, field="", new_value=None, payload=dict(
            meeting_date=_d(form.get("sal_date")) or date.today().isoformat(),
            company=(form.get("sal_company") or "").strip(), note=form["sal_note"].strip()),
            reason="SAL note entered by the recipient", evidence=ev, confidence=1.0, is_inference=False))
    summary = f"Manual entry from Outlook for {target}: {len(changes)} change(s)."
    return summary, changes


def suggest_form(subject: str, body: str) -> dict:
    """Pre-fill the panel from the email (AI when available, otherwise simple rules). Nothing is saved."""
    from core.ai import analyze
    from core.clock import plan_date
    summary, changes, analysis, model = analyze(f"Subject: {subject}\n\n{body}", today=plan_date())
    form: dict = {}
    for c in changes:
        if c["op"] == "update_task" and c.get("task_code"):
            form.setdefault("task_code", c["task_code"])
            if c["task_code"] != form["task_code"]:
                continue
            if c["field"] in ("start_date", "due_date", "plan_state", "status", "title"):
                form[c["field"]] = c["new_value"]
            if c["field"] == "resources" and c.get("new_value"):
                form["resources"] = [r.strip() for r in c["new_value"].split(";") if r.strip()]
        elif c["op"] == "create_task" and not form.get("task_code") and c.get("payload"):
            p = c["payload"]
            form.update(task_code="", project_code=p.get("project_code", ""), title=p.get("title", ""),
                        start_date=p.get("start_date") or "", due_date=p.get("due_date") or "",
                        plan_state=p.get("plan_state", "planned"), is_milestone=bool(p.get("is_milestone")),
                        resources=[r[1] if isinstance(r, (list, tuple)) else r for r in p.get("resources", [])])
        elif c["op"] == "add_sal_entry" and c.get("payload"):
            form.setdefault("sal_note", c["payload"].get("note", ""))
            form.setdefault("sal_date", c["payload"].get("meeting_date") or "")
    if not form:  # still try to find dates in the text for a new meeting
        m = re.findall(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b", body)
        if m:
            d, mo, y = m[0]
            try:
                yy = int(y) + (2000 if y and len(y) == 2 else 0) if y else plan_date().year
                form["start_date"] = form["due_date"] = date(yy, int(mo), int(d)).isoformat()
            except ValueError:
                pass
        form.setdefault("title", subject)
    return dict(form=form, summary=summary, questions=analysis.get("questions", []), model=model)
