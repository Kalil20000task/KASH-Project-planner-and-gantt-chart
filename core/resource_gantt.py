"""HTML/CSS resource Gantt that reproduces the client's Excel layout:
groups (Operativi / Collaboratori / Management / Fornitori) -> resources -> stacked activity bars,
one column per day, grey weekends, red 'today' line, light bars = activities, dark bars = milestones,
dashed border = planned, solid border = fixed."""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd

DEFAULT_GROUPS = ["Operativi", "Collaboratori", "Management", "Fornitori"]
MONTHS = ["", "GENNAIO", "FEBBRAIO", "MARZO", "APRILE", "MAGGIO", "GIUGNO", "LUGLIO", "AGOSTO",
          "SETTEMBRE", "OTTOBRE", "NOVEMBRE", "DICEMBRE"]
WEEKDAYS = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]

DAY_W = 42
LANE_H = 20
GROUP_W = 26
NAME_W = 200


def lighten(hex_color: str, amount: float = 0.55) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    r, g, b = (int(v + (255 - v) * amount) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _pack(bars: list[dict]) -> int:
    """Assign a lane to each bar (no overlaps in a lane). Returns number of lanes."""
    lanes_end: list[date] = []
    for b in sorted(bars, key=lambda x: (x["start"], -(x["end"] - x["start"]).days, x["code"])):
        for i, end in enumerate(lanes_end):
            if b["start"] > end:
                b["lane"], lanes_end[i] = i, b["end"]
                break
        else:
            b["lane"] = len(lanes_end)
            lanes_end.append(b["end"])
    return max(1, len(lanes_end))


def build_resource_gantt_html(tasks: pd.DataFrame, assignments: pd.DataFrame, projects: list[dict],
                              today: date, resource_order: list[tuple[str, str]] | None = None,
                              selected: date | None = None,
                              highlight: set[str] | None = None) -> tuple[str, int]:
    highlight = highlight or set()
    if tasks.empty:
        return "<p style='font-family:sans-serif'>No tasks.</p>", 60
    proj = {p["code"]: p for p in projects}
    marks = [today] + ([selected] if selected else [])
    d0 = min([tasks["start_date"].min()] + marks)
    d0 = d0 - timedelta(days=d0.weekday())  # start on Monday like the sheet
    d1 = max([tasks["due_date"].max()] + marks) + timedelta(days=3)
    ndays = (d1 - d0).days + 1
    days = [d0 + timedelta(days=i) for i in range(ndays)]
    width = ndays * DAY_W

    t_by_id = tasks.set_index("id")
    rows: dict[tuple[str, str], list[dict]] = {}
    for _, a in assignments.iterrows():
        if a["task_id"] not in t_by_id.index:
            continue
        t = t_by_id.loc[a["task_id"]]
        rows.setdefault((a["resource_group"] or "Other", a["resource"]), []).append(dict(
            code=t["code"], title=t["title"], project=t["project"], start=t["start_date"], end=t["due_date"],
            planned=t["plan_state"] == "planned", milestone=bool(t["is_milestone"]), status=t["status"],
            progress=int(t["progress"] or 0)))

    order = list(resource_order or [])
    for k in sorted(rows):
        if k not in order:
            order.append(k)
    groups = list(DEFAULT_GROUPS) + [g for g, _ in order if g not in DEFAULT_GROUPS]
    groups = list(dict.fromkeys(groups))

    def x(d: date) -> int:
        return (d - d0).days * DAY_W

    # ---- background layer per row (weekends + today)
    weekend_divs = "".join(f"<div class='we' style='left:{x(d)}px'></div>" for d in days if d.weekday() >= 5)
    today_div = f"<div class='today' style='left:{x(today) + DAY_W // 2}px'></div>" if d0 <= today <= d1 else ""
    sel_div = (f"<div class='sel' style='left:{x(selected) + DAY_W // 2}px'></div>"
               if selected and selected != today and d0 <= selected <= d1 else "")
    bg = weekend_divs + sel_div + today_div

    # ---- header
    months_html, i = "", 0
    while i < ndays:
        m = days[i].month
        j = i
        while j < ndays and days[j].month == m:
            j += 1
        months_html += f"<div class='mon' style='left:{i * DAY_W}px;width:{(j - i) * DAY_W}px'>{MONTHS[m]} {days[i].year}</div>"
        i = j
    daynums = "".join(f"<div class='dn{' wk' if d.weekday() >= 5 else ''}{' td' if d == today else ''}{' sd' if selected and d == selected and d != today else ''}' "
                      f"style='left:{x(d)}px'>{d.day}<br><span>{WEEKDAYS[d.weekday()]}</span></div>" for d in days)
    legend = "".join(
        f"<span class='chip' style='background:{lighten(p['color'])};border-color:{p['color']}'>{html.escape(p['name'].upper())}</span>"
        for p in projects if p["code"] in set(tasks["project"]))

    # ---- body
    body = ""
    total_h = 0
    for g in groups:
        members = [k for k in order if k[0] == g]
        block_rows = ""
        block_h = 0
        if not members:
            block_h = 90  # empty group (e.g. Collaboratori) still shown, like the sheet
            block_rows = f"<div class='row' style='height:{block_h}px'><div class='name'></div>" \
                         f"<div class='tl' style='width:{width}px'>{bg}</div></div>"
        for k in members:
            bars = rows.get(k, [])
            lanes = _pack(bars)
            h = lanes * LANE_H + 8
            block_h += h
            bar_html = ""
            for b in bars:
                p = proj.get(b["project"], {"color": "#2f5597"})
                fill = p["color"] if b["milestone"] else lighten(p["color"])
                txt = "#fff" if b["milestone"] else "#111"
                border = "2px dashed #222" if b["planned"] else "1px solid #222"
                if b["code"] in highlight:
                    border = "3px solid #dc2626"
                left = x(b["start"]) + 1
                w = ((b["end"] - b["start"]).days + 1) * DAY_W - 2
                tip = (f"{b['code']} - {b['title']}\n{b['start']:%d/%m} → {b['end']:%d/%m} · "
                       f"{'planned' if b['planned'] else 'fixed'} · {b['status']} {b['progress']}%")
                bar_html += (f"<div class='bar' title='{html.escape(tip, quote=True)}' style='left:{left}px;"
                             f"top:{4 + b['lane'] * LANE_H}px;width:{w}px;background:{fill};color:{txt};"
                             f"border:{border}'>{html.escape(b['title'])}</div>")
            block_rows += (f"<div class='row' style='height:{h}px'><div class='name'>{html.escape(k[1])}</div>"
                           f"<div class='tl' style='width:{width}px'>{bg}{bar_html}</div></div>")
        total_h += block_h
        body += (f"<div class='grp'><div class='glabel' style='height:{block_h}px'><span>{html.escape(g)}</span></div>"
                 f"<div class='grows'>{block_rows}</div></div>")

    css = f"""
    <style>
    body{{margin:0;font-family:Calibri,'Segoe UI',Arial,sans-serif;font-size:11px;color:#111}}
    .wrap{{overflow-x:auto;border:1px solid #d0d7de;border-radius:6px;background:#fff}}
    .inner{{width:{GROUP_W + NAME_W + width}px}}
    .legend{{padding:6px 8px;display:flex;gap:8px;flex-wrap:wrap;position:sticky;left:0}}
    .chip{{border:1px solid;padding:2px 8px;font-weight:600;font-size:11px}}
    .head{{display:flex;position:relative}}
    .corner{{width:{GROUP_W + NAME_W}px;flex:none;position:sticky;left:0;background:#fff;z-index:5;border-bottom:1px solid #999}}
    .hscale{{position:relative;height:52px;width:{width}px;border-bottom:1px solid #999}}
    .mon{{position:absolute;top:0;height:18px;background:#00b0f0;color:#fff;font-weight:700;text-align:center;
          line-height:18px;border-right:2px solid #fff;box-sizing:border-box}}
    .dn{{position:absolute;top:20px;width:{DAY_W}px;text-align:center;font-weight:700;line-height:14px}}
    .dn span{{font-weight:400;color:#555;font-size:10px}}
    .dn.wk{{background:#e7e6e6}} .dn.td{{color:#dc2626}}
    .grp{{display:flex;border-bottom:3px solid #d9d9d9}}
    .glabel{{width:{GROUP_W}px;flex:none;background:#00b0f0;color:#fff;font-weight:700;position:sticky;left:0;z-index:4;
             display:flex;align-items:center;justify-content:center;border-bottom:1px solid #fff}}
    .glabel span{{writing-mode:vertical-rl;transform:rotate(180deg)}}
    .row{{display:flex;border-bottom:1px solid #555}}
    .name{{width:{NAME_W}px;flex:none;background:#f8f9fa;font-weight:700;padding:0 6px;box-sizing:border-box;
           display:flex;align-items:center;position:sticky;left:{GROUP_W}px;z-index:3;border-right:1px solid #999}}
    .tl{{position:relative}}
    .we{{position:absolute;top:0;bottom:0;width:{DAY_W}px;background:#e7e6e6}}
    .today{{position:absolute;top:0;bottom:0;width:3px;margin-left:-1px;background:#ff0000;z-index:2}}
    .sel{{position:absolute;top:0;bottom:0;width:0;margin-left:-1px;border-left:3px dashed #2563eb;z-index:2}}
    .dn.sd{{color:#2563eb;outline:2px solid #2563eb;outline-offset:-2px}}
    .marks{{display:flex;gap:16px;align-items:center;font-size:11px;margin-left:auto;padding-right:8px}}
    .mk{{display:inline-block;width:18px;height:0;vertical-align:middle;margin-right:4px}}
    .bar{{position:absolute;height:{LANE_H - 3}px;box-sizing:border-box;white-space:nowrap;overflow:hidden;
          text-overflow:ellipsis;text-align:center;line-height:{LANE_H - 7}px;font-size:10.5px;padding:0 3px;z-index:1;cursor:default}}
    .bar:hover{{z-index:6;overflow:visible;min-width:fit-content}}
    </style>"""
    marks_html = (f"<span class='marks'><span><span class='mk' style='border-top:3px solid #ff0000'></span>"
                  f"Today {today:%d/%m/%Y}</span>"
                  + (f"<span><span class='mk' style='border-top:3px dashed #2563eb'></span>Selected {selected:%d/%m/%Y}</span>"
                     if selected and selected != today else "") + "</span>")
    page = (f"{css}<div class='wrap'><div class='inner'><div class='legend'>{legend}{marks_html}</div>"
            f"<div class='head'><div class='corner'></div><div class='hscale'>{months_html}{daynums}</div></div>"
            f"{body}</div></div>")
    focus = selected or today
    page += ("<script>window.addEventListener('load',()=>{const w=document.querySelector('.wrap');"
             f"if(w)w.scrollLeft=Math.max(0,{x(focus)}-3*{DAY_W});}});</script>")
    return page, total_h + 52 + 40 + 30
