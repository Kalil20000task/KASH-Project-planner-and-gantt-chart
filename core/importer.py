"""Load the client's baseline Gantt workbook into the database (projects, tasks, resource assignments)."""
from __future__ import annotations

import re
from pathlib import Path

from core import config
from core.clock import set_setting
from core.db import Assignment, Project, Task, session_scope
from core.excel_gantt import colors_for, merge_segments, parse_workbook

REGIONS = ["Piemonte", "Valle d'Aosta", "Lombardia", "Trentino", "Veneto", "Friuli", "Liguria", "Emilia",
           "Toscana", "Umbria", "Marche", "Lazio", "Abruzzo", "Molise", "Campania", "Puglia", "Basilicata",
           "Calabria", "Sicilia", "Sardegna"]


def find_baseline() -> Path | None:
    for folder in (config.BASE_DIR, config.BASE_DIR / "data"):
        hits = sorted(folder.glob("*baseline*.xlsx"))
        if hits:
            return hits[0]
    return None


def _project_code(name: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z]+", name) if len(w) > 2]
    if "PACS" in name.upper():
        return "PACS"
    return "".join(w[0] for w in words[:3]).upper() or "PRJ"


def _location(label: str) -> str:
    for r in REGIONS:
        if re.search(rf"\b{re.escape(r)}\b", label, re.IGNORECASE):
            return r
    return "Group"


def import_baseline(path: str | Path) -> dict:
    g = parse_workbook(path)
    activities = merge_segments(g.bars)
    with session_scope() as s:
        projects = {}
        for key, p in g.projects.items():
            light, dark = colors_for(key)
            dates = [a for a in activities if a["project_key"] == key]
            proj = Project(code=_project_code(p["name"]), name=p["name"].title(), color=dark,
                           description=f"Imported from {Path(path).name}",
                           start_date=min(a["start"] for a in dates) if dates else None,
                           end_date=max(a["end"] for a in dates) if dates else None)
            s.add(proj)
            projects[key] = proj
        s.flush()
        counters: dict[str, int] = {}
        for a in sorted(activities, key=lambda a: (a["project_key"], a["start"], a["label"])):
            proj = projects[a["project_key"]]
            counters[proj.code] = counters.get(proj.code, 0) + 1
            people = [r for gr, r in a["resources"] if gr != "Fornitori"]
            vendors = [r for gr, r in a["resources"] if gr == "Fornitori"]
            t = Task(project_id=proj.id, code=f"{proj.code}-{counters[proj.code]:02d}", title=a["label"],
                     status="not_started", plan_state=a["plan_state"], is_milestone=a["is_milestone"],
                     start_date=a["start"], due_date=a["end"], priority="medium",
                     assignee=people[0] if people else (vendors[0] if vendors else ""),
                     company=vendors[0] if vendors else "Internal", location=_location(a["label"]),
                     effort_days=float((a["end"] - a["start"]).days + 1), source=Path(path).name)
            s.add(t)
            s.flush()
            for gr, r in a["resources"]:
                s.add(Assignment(task_id=t.id, resource=r, resource_group=gr))
    if g.today:
        set_setting("plan_date", g.today.isoformat())
    set_setting("resource_order", "|".join(f"{gr}::{r}" for gr, r in g.resources))
    return dict(projects=len(g.projects), tasks=len(activities), segments=len(g.bars), today=g.today)
