"""Import the client's resource-based Gantt workbook (e.g. 'data/demo_baseline_02.11.xlsx').

Sheet layout (a typical hand-made planning sheet):
- row 1: month names ("NOVEMBRE 2026"), row 2: day numbers, row 3: weekday
- rows 4-5: project legend (cell fill colour = project colour)
- column B: resource group (Operativi / Collaboratori / Management / Fornitori)
- column C: resource name (person or vendor); following rows belong to the same resource
- bars: cells with text, extended by merged ranges
    fill light colour  -> activity, dark colour -> milestone / meeting
    mediumDashed border -> planned (not confirmed), thin border -> fixed
- a red-filled narrow column marks "today"; grey columns are weekends
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import openpyxl

MONTHS_IT = {"GENNAIO": 1, "FEBBRAIO": 2, "MARZO": 3, "APRILE": 4, "MAGGIO": 5, "GIUGNO": 6, "LUGLIO": 7,
             "AGOSTO": 8, "SETTEMBRE": 9, "OTTOBRE": 10, "NOVEMBRE": 11, "DICEMBRE": 12}


@dataclass
class Bar:
    resource: str
    group: str
    row: int
    label: str
    project_key: str      # fill key of the project
    is_milestone: bool
    plan_state: str       # planned / fixed
    start: date
    end: date


@dataclass
class ParsedGantt:
    projects: dict[str, dict] = field(default_factory=dict)   # fill key -> {name, color, milestone_color}
    bars: list[Bar] = field(default_factory=list)
    today: date | None = None
    resources: list[tuple[str, str]] = field(default_factory=list)  # (group, resource) in sheet order


def _fill_key(cell) -> str | None:
    f = cell.fill
    if not f or not f.fill_type or f.fill_type == "none":
        return None
    c = f.fgColor
    if c.type == "theme":
        return f"theme{c.theme}:{round(c.tint or 0, 2)}"
    if c.type == "rgb" and isinstance(c.rgb, str):
        return c.rgb.upper()
    return None


GREY = "FFE7E6E6"
RED = "FFFF0000"


def parse_workbook(path: str | Path) -> ParsedGantt:
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    out = ParsedGantt()

    # ---- column -> date
    year, month = None, None
    col_date: dict[int, date] = {}
    today_col = None
    prev_day = None
    for c in range(4, ws.max_column + 1):
        head = ws.cell(1, c).value
        header_here = False
        if isinstance(head, str):
            m = re.match(r"\s*([A-Za-z]+)\s+(\d{4})", head)
            if m and m.group(1).upper() in MONTHS_IT:
                month, year = MONTHS_IT[m.group(1).upper()], int(m.group(2))
                header_here = True
        day = ws.cell(2, c).value
        if isinstance(day, (int, float)):
            day = int(day)
            if prev_day is not None and day < prev_day and month is not None and not header_here:
                month = 1 if month == 12 else month + 1
                year = year + 1 if month == 1 else year
            col_date[c] = date(year, month, day)
            prev_day = day
        elif _fill_key(ws.cell(8, c)) == RED or _fill_key(ws.cell(9, c)) == RED:
            today_col = c
    if today_col:
        before = [d for cc, d in col_date.items() if cc < today_col]
        out.today = max(before) if before else None
    if out.today is None:
        m = re.search(r"(\d{1,2})\.(\d{1,2})", Path(path).stem)
        if m and col_date:
            out.today = date(next(iter(col_date.values())).year, int(m.group(2)), int(m.group(1)))

    # ---- projects legend (rows 4-5)
    for r in (4, 5):
        for c in range(4, ws.max_column + 1):
            v = ws.cell(r, c).value
            k = _fill_key(ws.cell(r, c))
            if isinstance(v, str) and k and k not in out.projects:
                out.projects[k] = {"name": v.strip()}
                break

    # ---- merged ranges lookup
    merged = {}
    for rng in ws.merged_cells.ranges:
        merged[(rng.min_row, rng.min_col)] = rng

    # ---- collect raw bars per row
    group_at: dict[int, str] = {}
    name_at: dict[int, str] = {}
    group = ""
    rows_bars: dict[int, list[Bar]] = {}
    for r in range(7, ws.max_row + 1):
        g = ws.cell(r, 2).value
        if isinstance(g, str) and g.strip():
            group = g.strip()
        group_at[r] = group
        rv = ws.cell(r, 3).value
        if isinstance(rv, str) and rv.strip():
            name_at[r] = rv.strip()
        for c in col_date:
            v = ws.cell(r, c).value
            if not isinstance(v, str) or not v.strip():
                continue
            cell = ws.cell(r, c)
            fk = _fill_key(cell)
            if fk in (None, GREY, RED):
                continue
            rng = merged.get((r, c))
            last_col = rng.max_col if rng else c
            cols = [cc for cc in range(c, last_col + 1) if cc in col_date]
            if not cols:
                continue
            dashed = any("dashed" in (getattr(cell.border, side).style or "").lower() for side in ("top", "left"))
            rows_bars.setdefault(r, []).append(Bar(
                resource="", group="", row=r, label=v.strip(), project_key=fk,
                is_milestone=bool(re.match(r"^M\d", v.strip())),
                plan_state="planned" if dashed else "fixed", start=col_date[cols[0]], end=col_date[cols[-1]]))

    # ---- assign each row to a resource. Rows with only meetings/milestones that sit directly above a
    # resource-name row belong to that next resource (that is how the sheet is drawn).
    name_rows = sorted(name_at)
    for r in sorted(set(rows_bars) | set(name_at)):
        if r in name_at:
            owner = r
        else:
            nxt = next((n for n in name_rows if n > r), None)
            prev = max((n for n in name_rows if n < r), default=None)
            only_ms = lambda rr: all(b.is_milestone for b in rows_bars.get(rr, []))
            if nxt is not None and all(only_ms(rr) for rr in range(r, nxt)):
                owner = nxt
            else:
                owner = prev if prev is not None else nxt
        for b in rows_bars.get(r, []):
            b.resource = name_at.get(owner, "(unassigned)")
            b.group = group_at.get(owner, "")
            out.bars.append(b)
    out.resources = [(group_at[n], name_at[n]) for n in name_rows]

    _assign_projects(out)
    return out


def _assign_projects(g: ParsedGantt) -> None:
    """Map each bar fill to a project. Legend fills are the light 'activity' colours; any other fill
    (darker shade of the same theme colour, or a solid RGB) is a milestone of the closest project."""
    legend = list(g.projects)
    theme_of = {k: k.split(":")[0] for k in legend if k.startswith("theme")}
    for b in g.bars:
        if b.project_key in g.projects:
            continue
        b.is_milestone = True
        match = next((k for k, t in theme_of.items() if b.project_key.startswith(t + ":")), None)
        if match is None:  # solid RGB (e.g. green 00B050) -> the project whose legend is green-ish
            match = _closest_legend(b.project_key, legend)
        g.projects[match].setdefault("milestone_key", b.project_key)
        b.project_key = match
    # also anything labelled "M<n>." is a milestone/meeting
    for b in g.bars:
        if re.match(r"^M\d", b.label):
            b.is_milestone = True


def _closest_legend(rgb: str, legend: list[str]) -> str:
    # Office default theme: 9 = green (accent6), 5 = orange (accent2 variants). Green RGB -> green legend.
    is_green = rgb.endswith("B050") or rgb.endswith("00FF00")
    for k in legend:
        if is_green and k.startswith("theme9"):
            return k
        if not is_green and not k.startswith("theme9"):
            return k
    return legend[0]


# ---- colours used for display (Office theme accents, light / dark)
THEME_COLORS = {
    "theme9": ("#a9d08e", "#00b050"),   # green: activity / milestone
    "theme5": ("#f4b183", "#c55a11"),   # orange
}


def colors_for(key: str) -> tuple[str, str]:
    return THEME_COLORS.get(key.split(":")[0], ("#9dc3e6", "#2f5597"))


def merge_segments(bars: list[Bar]) -> list[dict]:
    """Merge week-split segments of the same activity into tasks (project, label) with resources."""
    tasks: dict[tuple[str, str], dict] = {}
    for b in bars:
        k = (b.project_key, b.label)
        t = tasks.setdefault(k, dict(project_key=b.project_key, label=b.label, start=b.start, end=b.end,
                                     is_milestone=b.is_milestone, plan_states=set(), resources=[]))
        t["start"], t["end"] = min(t["start"], b.start), max(t["end"], b.end)
        t["plan_states"].add(b.plan_state)
        if (b.group, b.resource) not in t["resources"]:
            t["resources"].append((b.group, b.resource))
    for t in tasks.values():
        t["plan_state"] = "planned" if "planned" in t["plan_states"] else "fixed"
    return list(tasks.values())


if __name__ == "__main__":
    import sys
    g = parse_workbook(sys.argv[1])
    print("today:", g.today)
    print("projects:", g.projects)
    print("resources:", g.resources)
    for b in g.bars:
        print(f"{b.resource:32} {b.start} -> {b.end} {b.plan_state:7} {'MS' if b.is_milestone else '  '} "
              f"{g.projects[b.project_key]['name'][:12]:12} {b.label}")
    print(len(g.bars), "segments ->", len(merge_segments(g.bars)), "activities")
