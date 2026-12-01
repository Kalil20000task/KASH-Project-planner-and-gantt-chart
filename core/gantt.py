"""Plotly Gantt chart.

Conventions from the client brief:
- planned (baseline, not yet confirmed)  -> hatched / lighter bar
- fixed (confirmed by email, meeting...) -> solid bar
- red vertical line                      -> today
- diamonds                               -> milestones
- grey arrows                            -> finish-to-start dependencies
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import plotly.graph_objects as go

DAY_MS = 24 * 3600 * 1000


def build_gantt(tasks: pd.DataFrame, deps: pd.DataFrame, colors: dict[str, str],
                today: date | None = None, show_deps: bool = True, selected: date | None = None,
                highlight: set[str] | None = None) -> go.Figure:
    today = today or date.today()
    highlight = highlight or set()
    fig = go.Figure()
    if tasks.empty:
        fig.update_layout(height=200, annotations=[dict(text="No tasks", showarrow=False)])
        return fig

    df = tasks.dropna(subset=["start_date", "due_date"]).copy()
    df["label"] = df["code"] + "  " + df["title"].str.slice(0, 38)
    order = list(df.sort_values(["project", "start_date", "code"])["label"])
    bars = df[~df["is_milestone"]]

    for (proj, state), g in bars.groupby(["project", "plan_state"]):
        planned = state == "planned"
        start = pd.to_datetime(g["start_date"])
        dur = (pd.to_datetime(g["due_date"]) - start + timedelta(days=1)).dt.total_seconds() * 1000
        fig.add_trace(go.Bar(
            y=g["label"], x=dur, base=start.dt.strftime("%Y-%m-%d"), orientation="h",
            name=f"{proj} - {'planned' if planned else 'fixed'}",
            marker=dict(color=colors.get(proj, "#2563eb"),
                        opacity=1,
                        pattern=(dict(shape="/", fgcolor=colors.get(proj, "#2563eb"), bgcolor="white",
                                      size=7, solidity=0.35, fillmode="replace") if planned else dict(shape="")),
                        line=dict(color=["#dc2626" if c in highlight else colors.get(proj, "#2563eb")
                                         for c in g["code"]],
                                  width=[3 if c in highlight else 1 for c in g["code"]])),
            text=[f"{p}%" if p else "" for p in g["progress"]], textposition="inside", insidetextanchor="start",
            customdata=g[["code", "title", "assignee", "company", "location", "status", "plan_state",
                          "start_date", "due_date", "progress"]].astype(str).values,
            hovertemplate=("<b>%{customdata[0]}</b> %{customdata[1]}<br>%{customdata[2]} (%{customdata[3]})"
                           "<br>%{customdata[4]} - %{customdata[5]} / %{customdata[6]}"
                           "<br>%{customdata[7]} -> %{customdata[8]}  ·  %{customdata[9]}%<extra></extra>"),
        ))

    ms = df[df["is_milestone"]]
    if not ms.empty:
        fig.add_trace(go.Scatter(
            y=ms["label"], x=pd.to_datetime(ms["due_date"]), mode="markers", name="Milestone",
            marker=dict(symbol="diamond", size=16, color=[colors.get(p, "#111") for p in ms["project"]],
                        line=dict(color="#111", width=1)),
            customdata=ms[["code", "title", "due_date", "plan_state"]].astype(str).values,
            hovertemplate="<b>%{customdata[0]}</b> %{customdata[1]}<br>%{customdata[2]} (%{customdata[3]})<extra></extra>",
        ))

    if show_deps and not deps.empty:
        idx = df.set_index("id")
        for _, d in deps.iterrows():
            if d["depends_on_id"] not in idx.index or d["task_id"] not in idx.index:
                continue
            a, b = idx.loc[d["depends_on_id"]], idx.loc[d["task_id"]]
            x0 = datetime.combine(a["due_date"], datetime.min.time()) + (timedelta(days=0) if a["is_milestone"] else timedelta(days=1))
            x1 = datetime.combine(b["start_date"], datetime.min.time())
            fig.add_annotation(x=x1, y=b["label"], ax=x0, ay=a["label"], xref="x", yref="y", axref="x", ayref="y",
                               showarrow=True, arrowhead=2, arrowsize=1, arrowwidth=1, arrowcolor="#94a3b8",
                               opacity=0.8, text="")

    fig.add_shape(type="line", x0=today, x1=today, y0=0, y1=1, yref="paper", line=dict(color="#dc2626", width=2))
    fig.add_annotation(x=today, y=1.02, yref="paper", text="Today", showarrow=False, font=dict(color="#dc2626"))
    if selected and selected != today:
        fig.add_shape(type="line", x0=selected, x1=selected, y0=0, y1=1, yref="paper",
                      line=dict(color="#2563eb", width=2, dash="dash"))
        fig.add_annotation(x=selected, y=1.05, yref="paper", text=f"Selected {selected:%d/%m}", showarrow=False,
                           font=dict(color="#2563eb"))

    fig.update_layout(
        barmode="overlay", height=max(320, 34 * len(order) + 120), margin=dict(l=10, r=10, t=40, b=10),
        xaxis=dict(type="date", showgrid=True, gridcolor="rgba(148,163,184,0.25)", dtick="M1",
                   tickformat="%b %Y", ticklabelmode="period"),
        yaxis=dict(categoryorder="array", categoryarray=order, autorange="reversed", title=""),
        legend=dict(orientation="h", yanchor="bottom", y=1.04, x=0), hoverlabel=dict(align="left"),
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig
