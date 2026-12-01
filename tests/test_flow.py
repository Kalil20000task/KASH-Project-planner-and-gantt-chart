"""End-to-end tests of the proposal -> approval -> apply loop (offline, mock AI, temporary database).
Run:  python -m tests.test_flow
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp()).as_posix()}/test.db"
os.environ["AI_MODE"] = "mock"
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from core.ai import analyze  # noqa: E402
from core.apply import ValidationError, apply_decision, reject_proposal  # noqa: E402
from core.db import AuditLog, ChangeProposal, ProposedChange, SessionLocal, Task, session_scope  # noqa: E402
from core.excel_diff import diff_workbook  # noqa: E402
from core.ingest import extract_text, save_source  # noqa: E402
from core.proposals import create_proposal  # noqa: E402
from data.seed import seed  # noqa: E402

OK = []


def check(name, cond, detail=""):
    print(("PASS " if bool(cond) else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""))
    OK.append(bool(cond))


def task(title_part):
    with SessionLocal() as s:
        return next(t for t in s.scalars(select(Task)) if title_part.lower() in t.title.lower())


def propose_text(fname):
    data = (ROOT / "samples" / fname).read_bytes()
    stype, text, meta = extract_text(fname, data)
    sid, _ = save_source(stype, text, source_ref=fname, meta=meta, raw=data)
    summary, changes, analysis, model = analyze(text, meta=meta)
    return create_proposal(sid, summary, changes, analysis, model), analysis


def changes_of(pid):
    with SessionLocal() as s:
        return list(s.scalars(select(ProposedChange).where(ProposedChange.proposal_id == pid)))


seed(reset=True)

# A - confirmation / date change
t0 = task("Platform architecture design")
pid, _ = propose_text("01_email_confirm_architecture.txt")
ch = changes_of(pid)
check("A: proposal targets the right task", ch and all(c.task_id == t0.id for c in ch), [c.task_id for c in ch])
check("A: plan unchanged before approval", task("Platform architecture design").plan_state == t0.plan_state)
fix = [c.id for c in ch if c.field == "plan_state"]
apply_decision(pid, fix, "tester")
check("A: approval sets plan_state=fixed", task("Platform architecture design").plan_state == "fixed")
with SessionLocal() as s:
    logs = list(s.scalars(select(AuditLog).where(AuditLog.proposal_id == pid, AuditLog.status == "applied")))
check("A: audit log has old and new value", logs and logs[0].old_value == "planned" and logs[0].new_value == "fixed")

# B - rejection leaves data unchanged
t1 = task("Interface testing Toscana")
sid, _ = save_source("email", "assign change test")
pid = create_proposal(sid, "test", [dict(op="update_task", task_code=t1.code, field="assignee",
                                         new_value="Chiara Lombardi", reason="r", evidence="e", confidence=0.9)])
reject_proposal(pid, "tester")
check("B: rejected proposal leaves assignee", task("Interface testing Toscana").assignee == t1.assignee)
with SessionLocal() as s:
    check("B: proposal status rejected", s.get(ChangeProposal, pid).status == "rejected")

# C - new task only after approval, missing dates not invented
sid, _ = save_source("email", "new task test")
pid = create_proposal(sid, "new", [dict(op="create_task", payload=dict(project_code="TCP", title="Puglia device meeting",
                                     start_date=None, due_date=None, plan_state="planned", is_milestone=True,
                                     resources=[["", "Davide Greco"]]), reason="r", evidence="e", confidence=0.8)])
with SessionLocal() as s:
    check("C: task not created before approval", not any(t.title == "Puglia device meeting" for t in s.scalars(select(Task))))
try:
    apply_decision(pid, [c.id for c in changes_of(pid)], "tester")
    check("C: missing dates rejected (not invented)", False)
except ValidationError:
    check("C: missing dates rejected (not invented)", True)
with session_scope() as s:  # reviewer fills the date, then approves
    c = s.get(ProposedChange, changes_of(pid)[0].id)
    c.payload = dict(c.payload, start_date="2026-11-19", due_date="2026-11-19")
apply_decision(pid, [c.id for c in changes_of(pid)], "tester")
with SessionLocal() as s:
    check("C: task created after approval", any(t.title == "Puglia device meeting" for t in s.scalars(select(Task))))

# D - ambiguous
pid, analysis = propose_text("04_email_ambiguous.txt")
check("D: ambiguity flagged, no changes", not changes_of(pid) and analysis["questions"])

# Injection
pid, analysis = propose_text("05_email_injection.txt")
check("Injection: no changes proposed", not changes_of(pid))

# E - invalid and stale
t2 = task("Cloud environment setup")
sid, _ = save_source("email", "invalid test")
pid = create_proposal(sid, "bad", [dict(op="update_task", task_code=t2.code, field="due_date", new_value="2026-01-01",
                                        reason="r", evidence="e", confidence=1),
                                   dict(op="update_task", task_code=t2.code, field="notes", new_value="should not save",
                                        reason="r", evidence="e", confidence=1)])
try:
    apply_decision(pid, [c.id for c in changes_of(pid)], "tester")
    check("E: end before start rejected", False)
except ValidationError:
    check("E: end before start rejected", True)
check("E: no partial update", task("Cloud environment setup").notes == "")
sid, _ = save_source("email", "stale test")
pid = create_proposal(sid, "stale", [dict(op="update_task", task_code=t2.code, field="priority", new_value="high",
                                          reason="r", evidence="e", confidence=1)])
with session_scope() as s:  # someone else changes the task meanwhile
    t = s.get(Task, t2.id)
    t.priority, t.version = "low", t.version + 1
try:
    apply_decision(pid, [c.id for c in changes_of(pid)], "tester")
    check("E: stale proposal rejected", False)
except ValidationError:
    check("E: stale proposal rejected", True)

# Excel Gantt update
upd = next((ROOT / "samples").glob("*update*.xlsx"), None)
if upd:
    data = upd.read_bytes()
    summary, ch2, analysis = diff_workbook(data, upd.name)
    sid, _ = save_source("xlsx_gantt", "", source_ref=upd.name, raw=data)
    pid = create_proposal(sid, summary, ch2, analysis, "excel")
    n = len(changes_of(pid))
    res = apply_decision(pid, [c.id for c in changes_of(pid)], "tester")
    check("Excel: update file produces and applies changes", n >= 8 and res["applied"] == n, summary)
    summary2, ch3, _ = diff_workbook(data, upd.name)
    check("Excel: re-comparing after apply gives no further date/state changes",
          not [c for c in ch3 if c["op"] == "update_task"], [ (c['task_code'], c['field']) for c in ch3][:5])
else:
    print("SKIP Excel test (no 'samples/*update*.xlsx' - run python -m data.demo_workbooks)")

print(f"\n{sum(OK)}/{len(OK)} checks passed")
sys.exit(0 if all(OK) else 1)
