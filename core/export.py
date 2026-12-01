"""Excel export of the CURRENT, APPROVED plan (pending proposals are never included).

Sheets:
  Gantt       - same layout as the client's workbook: groups / people as rows, one column per day,
                light fill = activity, dark fill = milestone/meeting, dashed border = planned, solid = fixed,
                grey = weekend, red header = today, blue header = selected date
  Activities  - one row per activity with dates, status, people, location, notes
  SAL         - progress-meeting notes
  History     - applied changes (audit log)
  Overview    - per project summary
"""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.repo import assignments_df, list_projects, resource_order, sal_df, tasks_df
from core.resource_gantt import DEFAULT_GROUPS, _pack, lighten

MONTHS = ["", "GENNAIO", "FEBBRAIO", "MARZO", "APRILE", "MAGGIO", "GIUGNO", "LUGLIO", "AGOSTO", "SETTEMBRE",
          "OTTOBRE", "NOVEMBRE", "DICEMBRE"]
WEEKDAYS = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]

BLUE = "FF00B0F0"
GREY = "FFE7E6E6"
NAME_BG = "FFF8F9FA"
thin = Side(style="thin", color="FF222222")
dashed = Side(style="mediumDashed", color="FF222222")
white_side = Side(style="thin", color="FFFFFFFF")


def _fill(hex_color: str) -> PatternFill:
    h = hex_color.lstrip("#").upper()
    return PatternFill("solid", fgColor=("FF" + h) if len(h) == 6 else h)


def _header(ws, row: int, values: list[str], widths: list[int] | None = None) -> None:
    for i, v in enumerate(values, 1):
        c = ws.cell(row, i, v)
        c.font = Font(bold=True, color="FFFFFFFF")
        c.fill = PatternFill("solid", fgColor="FF305496")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    if widths:
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row + 1, 1)
    ws.auto_filter.ref = f"A{row}:{get_column_letter(len(values))}{row}"


def build_workbook(project_ids: list[int] | None = None, today: date | None = None,
                   selected: date | None = None) -> bytes:
    today = today or date.today()
    tasks = tasks_df(project_ids)
    assign = assignments_df()
    projects = [p for p in list_projects() if not project_ids or p["id"] in project_ids]
    proj = {p["code"]: p for p in projects}
    wb = Workbook()

    # ------------------------------------------------------------------ Gantt sheet (client layout)
    ws = wb.active
    ws.title = "Gantt"
    if not tasks.empty:
        d0 = tasks["start_date"].min()
        d0 = d0 - timedelta(days=d0.weekday())
        d1 = tasks["due_date"].max() + timedelta(days=(6 - tasks["due_date"].max().weekday()))
        days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
        col0 = 4  # A: group label area, B: group, C: resource, D..: days
        col_of = {d: col0 + i for i, d in enumerate(days)}
        ws.column_dimensions["A"].width = 2
        ws.column_dimensions["B"].width = 5
        ws.column_dimensions["C"].width = 30
        for d, c in col_of.items():
            ws.column_dimensions[get_column_letter(c)].width = 6.5
        # header rows 1-3
        i = 0
        while i < len(days):
            m = days[i].month
            j = i
            while j < len(days) and days[j].month == m:
                j += 1
            c1, c2 = col_of[days[i]], col_of[days[j - 1]]
            ws.cell(1, c1, f"{MONTHS[m]} {days[i].year}")
            if c2 > c1:
                ws.merge_cells(start_row=1, start_column=c1, end_row=1, end_column=c2)
            for c in range(c1, c2 + 1):
                ws.cell(1, c).fill = _fill(BLUE)
            ws.cell(1, c1).font = Font(bold=True, color="FFFFFFFF")
            ws.cell(1, c1).alignment = Alignment(horizontal="center")
            i = j
        for d, c in col_of.items():
            a = ws.cell(2, c, d.day)
            b = ws.cell(3, c, WEEKDAYS[d.weekday()])
            for cell in (a, b):
                cell.alignment = Alignment(horizontal="center")
                if d.weekday() >= 5:
                    cell.fill = _fill(GREY)
            a.font = Font(bold=True)
            if d == today:
                a.fill = _fill("FFFF0000")
                a.font = Font(bold=True, color="FFFFFFFF")
            elif selected and d == selected:
                a.fill = _fill("FF2563EB")
                a.font = Font(bold=True, color="FFFFFFFF")
        # project legend rows 4-5
        ws.cell(4, 1, "Progetti").font = Font(bold=True)
        for r, p in enumerate(projects[:2], start=4):
            c = ws.cell(r, col0, p["name"].upper())
            c.fill = _fill(lighten(p["color"]))
            c.font = Font(bold=True, size=9)
            ws.merge_cells(start_row=r, start_column=col0, end_row=r, end_column=min(col0 + 12, col0 + len(days) - 1))

        # rows: groups -> resources -> lanes
        t_by_id = tasks.set_index("id")
        per_res: dict[tuple[str, str], list[dict]] = {}
        for _, a in assign.iterrows():
            if a["task_id"] not in t_by_id.index:
                continue
            t = t_by_id.loc[a["task_id"]]
            per_res.setdefault((a["resource_group"] or "Other", a["resource"]), []).append(dict(
                code=t["code"], title=t["title"], project=t["project"], start=t["start_date"], end=t["due_date"],
                planned=t["plan_state"] == "planned", milestone=bool(t["is_milestone"])))
        order = list(resource_order())
        for k in sorted(per_res):
            if k not in order:
                order.append(k)
        groups = list(dict.fromkeys(DEFAULT_GROUPS + [g for g, _ in order]))
        row = 7
        for g in groups:
            members = [k for k in order if k[0] == g]
            g_start = row
            if not members:
                row += 3
            for k in members:
                bars = per_res.get(k, [])
                lanes = _pack(bars)
                ws.cell(row, 3, k[1]).font = Font(bold=True)
                for rr in range(row, row + lanes):
                    ws.cell(rr, 3).fill = _fill(NAME_BG)
                    for d, c in col_of.items():
                        if d.weekday() >= 5:
                            ws.cell(rr, c).fill = _fill(GREY)
                for b in bars:
                    r = row + b["lane"]
                    c1, c2 = col_of.get(b["start"]), col_of.get(b["end"])
                    if c1 is None or c2 is None:
                        continue
                    p = proj.get(b["project"], {"color": "#2f5597"})
                    fill = _fill(p["color"] if b["milestone"] else lighten(p["color"]))
                    side = dashed if b["planned"] else thin
                    for c in range(c1, c2 + 1):
                        cell = ws.cell(r, c)
                        cell.fill = fill
                        cell.border = Border(top=side, bottom=side, left=side if c == c1 else None,
                                             right=side if c == c2 else None)
                    lab = ws.cell(r, c1, b["title"])
                    lab.font = Font(size=8, bold=b["milestone"], color="FF000000")
                    lab.alignment = Alignment(horizontal="center", vertical="center", shrink_to_fit=False)
                    if c2 > c1:
                        ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)
                # separator line under each resource
                for c in range(3, col0 + len(days)):
                    cell = ws.cell(row + lanes - 1, c)
                    cell.border = Border(left=cell.border.left, right=cell.border.right, top=cell.border.top,
                                         bottom=Side(style="thin", color="FF555555"))
                row += lanes
            g_end = row - 1
            gc = ws.cell(g_start, 2, g)
            if g_end > g_start:
                ws.merge_cells(start_row=g_start, start_column=2, end_row=g_end, end_column=2)
            gc.alignment = Alignment(text_rotation=90, horizontal="center", vertical="center")
            gc.font = Font(bold=True, color="FFFFFFFF")
            for rr in range(g_start, g_end + 1):
                ws.cell(rr, 2).fill = _fill(BLUE)
            row += 1  # gap between groups
        ws.cell(6, 1, "Risorse").font = Font(bold=True)
        ws.freeze_panes = ws.cell(4, col0)
        ws.sheet_view.zoomScale = 80
        legend = ("Light = activity · dark = meeting/milestone · dashed border = planned · solid = confirmed · "
                  "grey = weekend · red day = today · blue day = selected date")
        ws.cell(row + 1, 3, legend).font = Font(italic=True, size=9, color="FF605E5C")
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    # ------------------------------------------------------------------ Activities
    wa = wb.create_sheet("Activities")
    _header(wa, 1, ["Code", "Project", "Activity", "Type", "Start", "End", "Planning", "Status", "Progress %",
                    "People / companies", "Location", "Notes", "Last update"],
            [10, 9, 46, 11, 11, 11, 11, 12, 10, 40, 12, 40, 18])
    res_by_task = assign.groupby("task_id")["resource"].apply(lambda s: ", ".join(s)).to_dict() if not assign.empty else {}
    for i, t in enumerate(tasks.sort_values(["project", "start_date", "code"]).itertuples(), start=2):
        vals = [t.code, t.project, t.title, "Milestone" if t.is_milestone else "Activity", t.start_date, t.due_date,
                "Confirmed" if t.plan_state == "fixed" else "Planned", t.status.replace("_", " "), t.progress,
                res_by_task.get(t.id, ""), t.location, t.notes or "",
                t.updated_at.strftime("%d/%m/%Y %H:%M") if isinstance(t.updated_at, datetime) else ""]
        for j, v in enumerate(vals, 1):
            c = wa.cell(i, j, v)
            if j in (5, 6) and v:
                c.number_format = "DD/MM/YYYY"
            if j in (10, 12):
                c.alignment = Alignment(wrap_text=True, vertical="top")
        p = proj.get(t.project)
        if p:
            wa.cell(i, 2).fill = _fill(lighten(p["color"]))

    # ------------------------------------------------------------------ SAL
    wsal = wb.create_sheet("SAL")
    _header(wsal, 1, ["Date", "Activity", "Company", "Note"], [12, 12, 30, 90])
    for i, r in enumerate(sal_df(project_ids).itertuples(), start=2):
        wsal.cell(i, 1, r.date).number_format = "DD/MM/YYYY"
        wsal.cell(i, 2, r.task)
        wsal.cell(i, 3, r.company)
        wsal.cell(i, 4, r.note).alignment = Alignment(wrap_text=True, vertical="top")

    # ------------------------------------------------------------------ History
    from sqlalchemy import select
    from core.db import AuditLog, SessionLocal, SourceItem, Task
    wh = wb.create_sheet("History")
    _header(wh, 1, ["When", "Action", "Activity", "Field", "Old value", "New value", "Approved by", "Source"],
            [17, 14, 40, 12, 28, 28, 18, 40])
    with SessionLocal() as s:
        codes = {t.id: f"{t.code} {t.title}" for t in s.scalars(select(Task))}
        srcs = {x.id: f"{x.source_type}: {x.subject or x.source_ref}" for x in s.scalars(select(SourceItem))}
        logs = list(s.scalars(select(AuditLog).where(AuditLog.status == "applied").order_by(AuditLog.id)))
        for i, l in enumerate(logs, start=2):
            for j, v in enumerate([l.created_at.strftime("%d/%m/%Y %H:%M"), l.action, codes.get(l.task_id, ""),
                                   l.field, l.old_value, l.new_value, l.actor, srcs.get(l.source_item_id, "")], 1):
                wh.cell(i, j, v)

    # ------------------------------------------------------------------ Overview
    wo = wb.create_sheet("Overview", 0)
    wo["A1"] = "KASH - project plan export"
    wo["A1"].font = Font(bold=True, size=14)
    wo["A2"] = f"Exported {datetime.now():%d/%m/%Y %H:%M} · only approved data (pending proposals excluded)"
    wo["A2"].font = Font(italic=True, color="FF605E5C")
    _header(wo, 4, ["Project", "Name", "Start", "End", "Activities", "Confirmed", "Planned", "Done", "Overdue"],
            [10, 42, 12, 12, 11, 11, 10, 8, 9])
    wo.auto_filter.ref = None
    for i, p in enumerate(projects, start=5):
        pt = tasks[tasks["project"] == p["code"]]
        vals = [p["code"], p["name"], pt["start_date"].min() if len(pt) else None, pt["due_date"].max() if len(pt) else None,
                len(pt), int((pt["plan_state"] == "fixed").sum()), int((pt["plan_state"] == "planned").sum()),
                int((pt["status"] == "done").sum()), int(((pt["due_date"] < today) & (pt["status"] != "done")).sum())]
        for j, v in enumerate(vals, 1):
            c = wo.cell(i, j, v)
            if j in (3, 4) and v:
                c.number_format = "DD/MM/YYYY"
        wo.cell(i, 1).fill = _fill(lighten(p["color"]))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
