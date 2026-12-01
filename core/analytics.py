"""Read-only figures for the Map & charts page (no writes to the database)."""
from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache

import pandas as pd
from sqlalchemy import select

from core import config
from core.db import AuditLog, SessionLocal, SourceItem

GEO_FILE = config.BASE_DIR / "data" / "italy_regions.geojson"

HEALTH = {  # order = legend order
    "at_risk": ("At risk (overdue)", "#dc2626"),
    "due_soon": ("Deadline in next 14 days", "#f59e0b"),
    "on_track": ("On track", "#16a34a"),
    "done": ("Completed", "#94a3b8"),
}
NO_ACTIVITY = "#e5e7eb"


@lru_cache(maxsize=1)
def italy_geojson() -> dict:
    return json.loads(GEO_FILE.read_text(encoding="utf-8"))


def region_names() -> list[str]:
    return [f["properties"]["name"] for f in italy_geojson()["features"]]


def canonical_region(label: str) -> str | None:
    """'Emilia' -> 'Emilia-Romagna', "Valle d'Aosta" -> "Valle d'Aosta/Vallée d'Aoste"; None if not a region."""
    if not label:
        return None
    low = label.strip().lower()
    for name in region_names():
        if name.lower() == low or name.lower().startswith(low) or low.startswith(name.lower().split("/")[0]):
            return name
    return None


def _health(open_tasks: pd.DataFrame, total: int, today: date) -> str:
    if total and open_tasks.empty:
        return "done"
    if (open_tasks["due_date"] < today).any():
        return "at_risk"
    if ((open_tasks["due_date"] >= today) & (open_tasks["due_date"] <= today + timedelta(days=14))).any():
        return "due_soon"
    return "on_track"


def region_summary(df: pd.DataFrame, today: date) -> pd.DataFrame:
    """One row per region that has activities: counts, health and a short task list for hover."""
    cols = ["region", "activities", "open", "overdue", "due_14d", "confirmed", "planned", "health",
            "health_label", "color", "tasks"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    d = df.copy()
    d["region"] = d["location"].map(canonical_region)
    d = d[d["region"].notna()]
    rows = []
    for region, g in d.groupby("region"):
        op = g[g["status"] != "done"]
        h = _health(op, len(g), today)
        lines = [f"{r.code} · {r.title[:38]} ({r.start_date:%d/%m}–{r.due_date:%d/%m})"
                 for r in g.sort_values("start_date").itertuples() if r.start_date and r.due_date]
        rows.append(dict(region=region, activities=len(g), open=len(op),
                         overdue=int((op["due_date"] < today).sum()),
                         due_14d=int(((op["due_date"] >= today) & (op["due_date"] <= today + timedelta(days=14))).sum()),
                         confirmed=int((g["plan_state"] == "fixed").sum()),
                         planned=int((g["plan_state"] == "planned").sum()),
                         health=h, health_label=HEALTH[h][0], color=HEALTH[h][1],
                         tasks="<br>".join(lines[:8]) + ("<br>…" if len(lines) > 8 else "")))
    return pd.DataFrame(rows, columns=cols)


def region_centres() -> dict[str, tuple[float, float]]:
    return {f["properties"]["name"]: (f["properties"]["lat"], f["properties"]["lon"])
            for f in italy_geojson()["features"]}


def plan_mix(df: pd.DataFrame) -> pd.DataFrame:
    """Confirmed vs planned activities per project."""
    if df.empty:
        return pd.DataFrame(columns=["project", "state", "count"])
    m = df.assign(state=df["plan_state"].map({"fixed": "Confirmed", "planned": "Planned"}))
    return m.groupby(["project", "state"]).size().reset_index(name="count")


def status_mix(df: pd.DataFrame, today: date) -> pd.DataFrame:
    """Activities per project by health bucket (done / overdue / due soon / on track)."""
    if df.empty:
        return pd.DataFrame(columns=["project", "bucket", "count"])

    def bucket(r):
        if r.status == "done":
            return HEALTH["done"][0]
        if r.due_date and r.due_date < today:
            return HEALTH["at_risk"][0]
        if r.due_date and r.due_date <= today + timedelta(days=14):
            return HEALTH["due_soon"][0]
        return HEALTH["on_track"][0]

    m = df.assign(bucket=[bucket(r) for r in df.itertuples()])
    return m.groupby(["project", "bucket"]).size().reset_index(name="count")


def _workdays(a: date, b: date) -> list[date]:
    return [a + timedelta(days=i) for i in range((b - a).days + 1) if (a + timedelta(days=i)).weekday() < 5]


def weekly_load(df: pd.DataFrame, assignments: pd.DataFrame) -> pd.DataFrame:
    """Working days of activity per person/company per week (Monday of the week)."""
    cols = ["resource", "group", "week", "days"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    who: dict[int, list[tuple[str, str]]] = {}
    for a in assignments.itertuples():
        who.setdefault(a.task_id, []).append((a.resource, a.resource_group))
    rows = []
    for t in df.itertuples():
        if not (t.start_date and t.due_date):
            continue
        people = who.get(t.id) or [(t.assignee or t.company or "Unassigned", "")]
        for day in _workdays(t.start_date, t.due_date):
            wk = day - timedelta(days=day.weekday())
            for res, grp in people:
                rows.append((res, grp or "", wk, 1))
    if not rows:
        return pd.DataFrame(columns=cols)
    out = pd.DataFrame(rows, columns=cols).groupby(["resource", "group", "week"], as_index=False)["days"].sum()
    return out


def change_activity() -> pd.DataFrame:
    """Applied changes per day and per channel (email, outlook, teams, audio, …) from the audit log."""
    with SessionLocal() as s:
        src = {i.id: i.source_type for i in s.scalars(select(SourceItem))}
        rows = [dict(day=a.created_at.date(), channel=src.get(a.source_item_id, "manual"))
                for a in s.scalars(select(AuditLog).where(AuditLog.status == "applied"))]
    if not rows:
        return pd.DataFrame(columns=["day", "channel", "changes"])
    return pd.DataFrame(rows).groupby(["day", "channel"]).size().reset_index(name="changes")


def intake_by_channel() -> pd.DataFrame:
    """Received items per channel and processing status."""
    with SessionLocal() as s:
        rows = [dict(channel=i.source_type, status=i.status) for i in s.scalars(select(SourceItem))]
    if not rows:
        return pd.DataFrame(columns=["channel", "status", "items"])
    return pd.DataFrame(rows).groupby(["channel", "status"]).size().reset_index(name="items")
