"""Checks for the Map & charts calculations (offline, temporary database).
Run:  python -m tests.test_analytics
"""
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp()).as_posix()}/test.db"
os.environ["AI_MODE"] = "mock"
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from core.analytics import (canonical_region, italy_geojson, plan_mix, region_summary, status_mix,  # noqa: E402
                            weekly_load)

OK = []


def check(name, cond, detail=""):
    print(("PASS " if bool(cond) else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""))
    OK.append(bool(cond))


geo = italy_geojson()
check("Map: 20 Italian regions bundled", len(geo["features"]) == 20)
check("Regions: short names map to official names",
      canonical_region("Emilia") == "Emilia-Romagna" and canonical_region("Trentino").startswith("Trentino")
      and canonical_region("Valle d'Aosta").startswith("Valle") and canonical_region("Group") is None)

T = date(2026, 11, 20)
df = pd.DataFrame([
    dict(id=1, code="A-1", project="DTI", title="Late task", status="in_progress", plan_state="fixed",
         start_date=date(2026, 11, 2), due_date=date(2026, 11, 10), location="Veneto", assignee="X", company=""),
    dict(id=2, code="A-2", project="DTI", title="Soon", status="not_started", plan_state="planned",
         start_date=date(2026, 11, 23), due_date=date(2026, 11, 27), location="Calabria", assignee="Y", company=""),
    dict(id=3, code="A-3", project="PACS", title="Done", status="done", plan_state="fixed",
         start_date=date(2026, 11, 2), due_date=date(2026, 11, 6), location="Marche", assignee="X", company=""),
    dict(id=4, code="A-4", project="PACS", title="Central", status="not_started", plan_state="planned",
         start_date=date(2026, 12, 14), due_date=date(2026, 12, 18), location="Group", assignee="Y", company=""),
])
rs = region_summary(df, T).set_index("region")
check("Map: overdue region is 'at risk'", rs.loc["Veneto", "health"] == "at_risk")
check("Map: deadline within 14 days is 'due soon'", rs.loc["Calabria", "health"] == "due_soon")
check("Map: all-done region is 'completed'", rs.loc["Marche", "health"] == "done")
check("Map: group-wide activities are not placed on a region", len(rs) == 3)

pm = plan_mix(df).set_index(["project", "state"])["count"]
check("Chart: confirmed vs planned counts", pm[("DTI", "Confirmed")] == 1 and pm[("PACS", "Planned")] == 1)
sm = status_mix(df, T)
check("Chart: status buckets cover every activity", sm["count"].sum() == len(df))

assign = pd.DataFrame([dict(task_id=1, resource="Alice", resource_group="Ops")],
                      columns=["task_id", "resource", "resource_group"])
wl = weekly_load(df, assign)
alice = wl[wl["resource"] == "Alice"]["days"].sum()
check("Workload: weekdays only (02/11-10/11 = 7 working days)", alice == 7, alice)
check("Workload: unassigned tasks fall back to the assignee", "Y" in set(wl["resource"]))

print(f"\n{sum(OK)}/{len(OK)} checks passed")
sys.exit(0 if all(OK) else 1)
