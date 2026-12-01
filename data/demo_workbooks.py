"""Generate the demo Gantt workbooks (fictional data) in the resource-based layout the parser expects.

    python -m data.demo_workbooks

Writes:
    data/demo_baseline_02.11.xlsx      the starting plan (loaded automatically on first start)
    samples/demo_update_10.11.xlsx     a later version of the same sheet, used to demo "Excel update -> proposals"

Layout (same as a typical hand-made resource Gantt in Excel):
    row 1 month ("NOVEMBRE 2026"), row 2 day number, row 3 weekday, rows 4-5 project legend (fill = project),
    column B resource group, column C resource name, one column per day, bars = merged cells with text.
    Light fill = activity, dark fill = milestone / meeting ("M1.2 - ..."), dashed border = planned, thin = confirmed.
All names, companies and projects are invented.
"""
from __future__ import annotations

import copy
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
START, END = date(2026, 11, 2), date(2026, 12, 27)
FIRST_COL = 4
MONTHS = ["", "GENNAIO", "FEBBRAIO", "MARZO", "APRILE", "MAGGIO", "GIUGNO", "LUGLIO", "AGOSTO", "SETTEMBRE",
          "OTTOBRE", "NOVEMBRE", "DICEMBRE"]
WEEKDAYS = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]

PROJECTS = {  # key -> (legend label, theme colour index)
    "TCP": ("TELEMONITORING CHRONIC PATIENTS", 9),   # green
    "ULI": ("UNIFIED LAB INFORMATION SYSTEM", 5),    # orange
}

RESOURCES = [  # (group, name) - groups as used by the planning team
    ("Operativi", "Marco Ferri"), ("Operativi", "Elena Santoro"), ("Operativi", "Davide Greco"),
    ("Collaboratori", "Chiara Lombardi"),
    ("Management", "Paolo De Luca"), ("Management", "Silvia Marini"),
    ("Fornitori", "MedLink Systems S.r.l."), ("Fornitori", "DataCare Italia S.p.A."),
]

D = lambda m, d: date(2026, m, d)  # noqa: E731

# label, project, start, end, confirmed?, resources
BASELINE = [
    ("M1.1 - Kick-off meeting", "TCP", D(11, 2), D(11, 2), True, ["Paolo De Luca", "Elena Santoro"]),
    ("Requirements workshop with clinicians", "TCP", D(11, 2), D(11, 4), True, ["Elena Santoro", "Paolo De Luca"]),
    ("Device inventory Puglia", "TCP", D(11, 3), D(11, 6), False, ["Davide Greco", "MedLink Systems S.r.l."]),
    ("Platform architecture design", "TCP", D(11, 5), D(11, 11), False, ["Marco Ferri", "MedLink Systems S.r.l."]),
    ("Cloud environment setup", "TCP", D(11, 12), D(11, 18), False, ["Marco Ferri"]),
    ("Integration with regional health record", "TCP", D(11, 16), D(11, 27), False,
     ["Elena Santoro", "DataCare Italia S.p.A."]),
    ("Remote monitoring pilot Puglia", "TCP", D(11, 30), D(12, 11), False, ["Davide Greco", "Chiara Lombardi"]),
    ("Clinical staff training", "TCP", D(12, 14), D(12, 18), False, ["Chiara Lombardi", "Silvia Marini"]),
    ("M1.2 - Go-live review", "TCP", D(12, 21), D(12, 21), False, ["Silvia Marini", "Paolo De Luca"]),

    ("Current lab workflow analysis", "ULI", D(11, 2), D(11, 6), True, ["Silvia Marini", "Chiara Lombardi"]),
    ("Data migration plan", "ULI", D(11, 9), D(11, 13), False, ["Elena Santoro"]),
    ("Privacy impact assessment", "ULI", D(11, 9), D(11, 20), False, ["Paolo De Luca"]),
    ("LIS server provisioning", "ULI", D(11, 16), D(11, 20), False, ["Marco Ferri", "DataCare Italia S.p.A."]),
    ("M2.1 - Steering committee", "ULI", D(11, 20), D(11, 20), False, ["Paolo De Luca", "Silvia Marini"]),
    ("Interface testing Toscana", "ULI", D(11, 23), D(12, 4), False, ["Davide Greco", "DataCare Italia S.p.A."]),
    ("Go-live Lombardia labs", "ULI", D(12, 9), D(12, 11), False, ["Marco Ferri", "Silvia Marini"]),
]


def updated_plan() -> list[tuple]:
    """The plan as the team redrew it on 10 November: confirmations, moved dates, a new meeting, a new person."""
    rows = {r[0]: list(r) for r in copy.deepcopy(BASELINE)}
    rows["Device inventory Puglia"][4] = True                                   # confirmed
    rows["Platform architecture design"][3], rows["Platform architecture design"][4] = D(11, 12), True
    rows["Cloud environment setup"][2], rows["Cloud environment setup"][3] = D(11, 16), D(11, 20)
    rows["Data migration plan"][4] = True
    rows["Privacy impact assessment"][5] = ["Paolo De Luca", "Chiara Lombardi"]  # extra person
    rows["Interface testing Toscana"][2], rows["Interface testing Toscana"][3] = D(11, 30), D(12, 9)
    rows["Go-live Lombardia labs"][2], rows["Go-live Lombardia labs"][3] = D(12, 14), D(12, 16)
    rows["M2.1 - Steering committee"][4] = True
    out = [tuple(v) for v in rows.values()]
    out.append(("M1.3 - Technical review with MedLink", "TCP", D(11, 13), D(11, 13), True,
                ["Marco Ferri", "MedLink Systems S.r.l."]))
    return out


def _fill(theme: int, tint: float) -> PatternFill:
    c = Color(theme=theme, tint=tint)
    return PatternFill(fill_type="solid", fgColor=c, bgColor=c)


GREY = PatternFill(fill_type="solid", fgColor="FFE7E6E6")
HEAD = PatternFill(fill_type="solid", fgColor="FF00B0F0")


def build(activities: list[tuple], path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Foglio1"
    days = [START + timedelta(i) for i in range((END - START).days + 1)]
    col = {d: FIRST_COL + i for i, d in enumerate(days)}
    thin, dash = Side(style="thin"), Side(style="mediumDashed")

    ws.column_dimensions["A"].width = 9
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 26
    for d, c in col.items():
        ws.column_dimensions[get_column_letter(c)].width = 5.2
        if d.day == 1 or d == START:
            ws.cell(1, c, f"{MONTHS[d.month]} {d.year}").font = Font(bold=True, color="FFFFFFFF")
        ws.cell(1, c).fill = HEAD
        ws.cell(2, c, d.day).alignment = Alignment(horizontal="center")
        ws.cell(3, c, WEEKDAYS[d.weekday()]).alignment = Alignment(horizontal="center")
        if d.weekday() >= 5:
            ws.cell(2, c).fill = ws.cell(3, c).fill = GREY

    # project legend (rows 4-5): light fill = the project's activity colour
    ws.cell(4, 1, "Progetti").font = Font(bold=True)
    for r, (key, (label, theme)) in zip((4, 5), PROJECTS.items()):
        ws.cell(r, FIRST_COL, label).fill = _fill(theme, 0.6)
        ws.cell(r, FIRST_COL).font = Font(bold=True, size=9)
        ws.merge_cells(start_row=r, start_column=FIRST_COL, end_row=r, end_column=FIRST_COL + 6)

    # pack each resource's bars into lanes (one sheet row per lane)
    ws.cell(7, 1, "Risorse").font = Font(bold=True)
    row = 7
    group_start: dict[str, int] = {}
    for group, name in RESOURCES:
        mine = sorted((a for a in activities if name in a[5]), key=lambda a: (a[2], a[0]))
        lanes: list[date] = []
        placed = []
        for a in mine:
            lane = next((i for i, last in enumerate(lanes) if last < a[2]), None)
            if lane is None:
                lanes.append(a[3])
                lane = len(lanes) - 1
            else:
                lanes[lane] = a[3]
            placed.append((lane, a))
        n_rows = max(1, len(lanes))
        if group not in group_start:
            group_start[group] = row
            ws.cell(row, 2, group).font = Font(bold=True)
        ws.cell(row, 3, name).font = Font(bold=True)
        for lane, (label, proj, s, e, confirmed, _) in placed:
            r, c0, c1 = row + lane, col[s], col[e]
            theme = PROJECTS[proj][1]
            cell = ws.cell(r, c0, label)
            cell.fill = _fill(theme, -0.25 if label.startswith("M") and label[1].isdigit() else 0.6)
            cell.font = Font(size=8)
            cell.alignment = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
            side = thin if confirmed else dash
            cell.border = Border(top=side, left=side, bottom=side, right=side)
            if c1 > c0:
                ws.merge_cells(start_row=r, start_column=c0, end_row=r, end_column=c1)
        for r in range(row, row + n_rows):
            for d, c in col.items():
                if d.weekday() >= 5 and ws.cell(r, c).value is None and not ws.cell(r, c).coordinate in ws.merged_cells:
                    ws.cell(r, c).fill = GREY
        row += n_rows + 1
    ws.freeze_panes = ws.cell(4, FIRST_COL)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def main() -> None:
    print(build(BASELINE, ROOT / "data" / "demo_baseline_02.11.xlsx"))
    print(build(updated_plan(), ROOT / "samples" / "demo_update_10.11.xlsx"))


if __name__ == "__main__":
    main()
