"""Fallback demo data (two invented projects), used only when no baseline workbook is found.

Run directly:  python -m data.seed --reset
The app also calls seed_if_empty() on start-up.
"""
from __future__ import annotations

import sys
from datetime import date

from core.db import Base, Project, SalEntry, Task, TaskDependency, engine, init_db, session_scope

D = date

PROJECTS = [
    dict(code="EHR", name="Digital health records - critical patients",
         description="Roll-out of the electronic medical record for ICU / critical-care patients, "
                     "starting from the Milan hospital (Lombardia).",
         color="#16a34a", start_date=D(2026, 10, 1), end_date=D(2027, 1, 29)),
    dict(code="RAD", name="Regional radiology image exchange",
         description="Integration with the regional platforms (Piemonte, Lazio) to send radiological images.",
         color="#7c3aed", start_date=D(2026, 9, 15), end_date=D(2027, 2, 1)),
]

# code, title, assignee, email, company, location, status, plan_state, start, due, progress, priority, milestone, deps
TASKS = [
    ("EHR-01", "Kick-off and requirements", "Giorgia Blu", "giorgia.blu@hospital-example.it", "Internal", "Group",
     "done", "fixed", D(2026, 10, 1), D(2026, 10, 9), 100, "medium", False, []),
    ("EHR-02", "Infrastructure definition", "Marco Ferri", "marco.ferri@hospital-example.it", "Internal", "Group",
     "in_progress", "fixed", D(2026, 10, 12), D(2026, 10, 30), 60, "high", False, ["EHR-01"]),
    ("EHR-03", "Vendor EHR software installation", "Marco Bianchi", "m.bianchi@alpha-example.com", "Fornitore Alpha",
     "Lombardia", "not_started", "planned", D(2026, 11, 3), D(2026, 11, 13), 0, "high", False, ["EHR-02"]),
    ("EHR-04", "Integration with hospital systems (ADT/LIS)", "Laura Verdi", "laura.verdi@hospital-example.it", "Internal",
     "Lombardia", "not_started", "planned", D(2026, 11, 16), D(2026, 12, 4), 0, "medium", False, ["EHR-03"]),
    ("EHR-05", "ICU staff training", "Sara Neri", "s.neri@alpha-example.com", "Fornitore Alpha", "Lombardia",
     "not_started", "planned", D(2026, 12, 7), D(2026, 12, 18), 0, "medium", False, ["EHR-04"]),
    ("EHR-06", "Go-live ICU Milano", "Giorgia Blu", "giorgia.blu@hospital-example.it", "Internal", "Ospedale Milano",
     "not_started", "planned", D(2027, 1, 11), D(2027, 1, 11), 0, "high", True, ["EHR-05"]),
    ("EHR-07", "Hypercare after go-live", "Marco Bianchi", "m.bianchi@alpha-example.com", "Fornitore Alpha",
     "Ospedale Milano", "not_started", "planned", D(2027, 1, 11), D(2027, 1, 29), 0, "medium", False, ["EHR-06"]),
    ("RAD-01", "Regional rules analysis (Piemonte, Lazio)", "Francesca Galli", "francesca.galli@hospital-example.it",
     "Internal", "Group", "done", "fixed", D(2026, 9, 15), D(2026, 10, 2), 100, "medium", False, []),
    ("RAD-02", "PACS gateway setup", "Luca Moretti", "l.moretti@beta-example.com", "Fornitore Beta", "Piemonte",
     "in_progress", "fixed", D(2026, 10, 5), D(2026, 10, 28), 40, "high", False, ["RAD-01"]),
    ("RAD-03", "Connection to Piemonte regional platform", "Luca Moretti", "l.moretti@beta-example.com",
     "Fornitore Beta", "Piemonte", "not_started", "planned", D(2026, 11, 2), D(2026, 11, 20), 0, "medium", False,
     ["RAD-02"]),
    ("RAD-04", "Connection to Lazio regional platform", "Paolo Conti", "paolo.conti@hospital-example.it", "Internal",
     "Lazio", "not_started", "planned", D(2026, 11, 23), D(2026, 12, 18), 0, "medium", False, ["RAD-02"]),
    ("RAD-05", "End-to-end test with Piemonte region", "Francesca Galli", "francesca.galli@hospital-example.it",
     "Internal", "Piemonte", "not_started", "planned", D(2027, 1, 7), D(2027, 1, 22), 0, "medium", False, ["RAD-03"]),
    ("RAD-06", "Go-live regional image exchange", "Francesca Galli", "francesca.galli@hospital-example.it", "Internal",
     "Group", "not_started", "planned", D(2027, 2, 1), D(2027, 2, 1), 0, "high", True, ["RAD-04", "RAD-05"]),
    ("RAD-07", "Privacy / DPIA documentation", "Giulia Romano", "giulia.romano@hospital-example.it", "Internal", "Group",
     "blocked", "fixed", D(2026, 10, 5), D(2026, 10, 16), 20, "high", False, []),
]

SAL = [
    ("RAD", "RAD-02", D(2026, 10, 14), "Fornitore Beta", "Gateway VM delivered; firewall rules for Piemonte still pending."),
    ("EHR", "EHR-02", D(2026, 10, 15), "Internal", "Server sizing approved; storage order placed."),
]


def seed(reset: bool = False) -> None:
    if reset:
        Base.metadata.drop_all(engine)
    init_db()
    with session_scope() as s:
        if s.query(Project).count():
            return
    # Prefer the client's real baseline workbook if it is in the project folder.
    from core.importer import find_baseline, import_baseline
    baseline = find_baseline()
    if baseline:
        print("Importing", baseline.name, import_baseline(baseline))
        return
    _seed_demo()


def _seed_demo() -> None:
    with session_scope() as s:
        projects = {}
        for p in PROJECTS:
            obj = Project(**p)
            s.add(obj)
            projects[p["code"]] = obj
        s.flush()
        tasks = {}
        for (code, title, who, mail, comp, loc, status, state, start, due, prog, prio, ms, _deps) in TASKS:
            t = Task(project_id=projects[code.split("-")[0]].id, code=code, title=title, assignee=who,
                     assignee_email=mail, company=comp, location=loc, status=status, plan_state=state,
                     start_date=start, due_date=due, progress=prog, priority=prio, is_milestone=ms,
                     effort_days=float((due - start).days + 1))
            s.add(t)
            tasks[code] = t
        s.flush()
        for row in TASKS:
            for dep in row[-1]:
                s.add(TaskDependency(task_id=tasks[row[0]].id, depends_on_id=tasks[dep].id))
        for pcode, tcode, d, comp, note in SAL:
            s.add(SalEntry(project_id=projects[pcode].id, task_id=tasks[tcode].id, meeting_date=d,
                           company=comp, note=note))


def seed_if_empty() -> None:
    seed(reset=False)


def needs_reseed() -> bool:
    """True when the DB still holds old demo data (from before the Excel import existed)
    while the client's baseline workbook is available."""
    from sqlalchemy import inspect, text
    from core.importer import find_baseline
    if not find_baseline():
        return False
    insp = inspect(engine)
    if "app_settings" not in insp.get_table_names():
        return True
    with engine.connect() as c:
        row = c.execute(text("SELECT value FROM app_settings WHERE key='plan_date'")).first()
    return row is None


if __name__ == "__main__":
    seed(reset="--reset" in sys.argv)
    print("Database seeded.")
