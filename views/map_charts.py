from datetime import timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core.analytics import (HEALTH, NO_ACTIVITY, change_activity, intake_by_channel, italy_geojson, plan_mix,
                            region_centres, region_summary, status_mix, weekly_load)
from core.clock import plan_date
from core.repo import assignments_df, tasks_df
from views.common import project_filter

CHANNEL = {"xlsx_gantt": "Excel update", "outlook_graph": "Outlook mailbox (auto)", "email": "Email file", "outlook": "Outlook button", "teams": "Teams",
           "audio": "Voice message", "text": "Pasted text", "pdf": "PDF", "docx": "Word", "manual": "Manual",
           "watcher": "Folder watcher", "auto_email": "Auto (email)", "auto_voice": "Auto (voice)",
           "outlook_audio": "Outlook voice msg", "teams_audio": "Teams voice msg", "api": "API", "inbox": "Inbox page"}

ids, colors, projects = project_filter()
today = plan_date()
df = tasks_df(ids)

st.title("Map & charts")
st.caption(f"Read-only view of the **approved plan** on {today:%d/%m/%Y} (the selected date). "
           "Pending proposals are not counted.")

# ------------------------------------------------------------------ Italy map
st.subheader("Where the work is")
rs = region_summary(df, today)
group_wide = len(df) - (int(rs["activities"].sum()) if not rs.empty else 0)

# Drawn as plain x/y shapes from the bundled boundary file -> works offline (no map tiles / CDN needed).
info = rs.set_index("region").to_dict("index") if not rs.empty else {}
fig = go.Figure()
legend_done = set()
for feat in italy_geojson()["features"]:
    name = feat["properties"]["name"]
    g = feat["geometry"]
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    xs, ys = [], []
    for poly in polys:
        ring = poly[0]
        xs += [pt[0] for pt in ring] + [None]
        ys += [pt[1] for pt in ring] + [None]
    r = info.get(name)
    if r:
        key = r["health"]
        label, color = HEALTH[key]
        hover = (f"<b>{name}</b> – {label}<br>{r['activities']} activities · {r['open']} open · "
                 f"{r['overdue']} overdue<br>{r['confirmed']} confirmed · {r['planned']} planned<br><br>{r['tasks']}")
        fig.add_trace(go.Scatter(x=xs, y=ys, fill="toself", fillcolor=color, mode="lines",
                                 line=dict(color="#ffffff", width=1.2), name=label, legendgroup=key,
                                 showlegend=key not in legend_done, hoveron="fills", text=hover, hoverinfo="text"))
        legend_done.add(key)
    else:
        fig.add_trace(go.Scatter(x=xs, y=ys, fill="toself", fillcolor=NO_ACTIVITY, mode="lines",
                                 line=dict(color="#ffffff", width=1), showlegend=False, hoveron="fills",
                                 text=f"<b>{name}</b><br>No activities", hoverinfo="text"))
if not rs.empty:  # activity-count bubbles
    c = region_centres()
    fig.add_trace(go.Scatter(
        x=[c[r][1] for r in rs["region"]], y=[c[r][0] for r in rs["region"]],
        text=rs["activities"].astype(str), mode="markers+text", showlegend=False, hoverinfo="skip",
        marker=dict(size=18 + rs["activities"] * 3, color="#0f2b4c", opacity=.9, line=dict(color="#fff", width=1.5)),
        textfont=dict(color="#fff", size=13)))
fig.update_xaxes(visible=False)
fig.update_yaxes(visible=False, scaleanchor="x", scaleratio=1.33)  # ~1/cos(41.9°): keeps Italy's real shape
fig.update_layout(height=640, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
                  plot_bgcolor="rgba(0,0,0,0)", hovermode="closest", dragmode=False,
                  legend=dict(x=0.62, y=0.98, bgcolor="rgba(255,255,255,.9)", bordercolor="#ddd", borderwidth=1))

left, right = st.columns([3, 2])
with left:
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    st.caption("Region boundaries: openpolis/geojson-italy (ISTAT data), CC BY 4.0. "
               "An activity appears on the map when its location is an Italian region.")
with right:
    m = st.columns(3)
    m[0].metric("Regions with work", len(rs))
    m[1].metric("Regional activities", int(rs["activities"].sum()) if not rs.empty else 0)
    m[2].metric("Group-wide", group_wide, help="Activities not tied to one region (e.g. central IT, data centre)")
    if rs.empty:
        st.info("No activity has a regional location yet.")
    else:
        view = rs.sort_values(["overdue", "due_14d", "activities"], ascending=False)
        st.dataframe(view[["region", "health_label", "activities", "open", "overdue", "due_14d", "confirmed", "planned"]]
                     .rename(columns={"health_label": "status", "due_14d": "due ≤14d"}),
                     hide_index=True, width="stretch")
        pick = st.selectbox("Show the activities of", ["—"] + view["region"].tolist())
        if pick != "—":
            from core.analytics import canonical_region
            sel = df[df["location"].map(canonical_region) == pick]
            st.dataframe(sel.sort_values("start_date")[["code", "title", "start_date", "due_date", "plan_state",
                                                        "status", "assignee"]],
                         hide_index=True, width="stretch")

st.divider()

# ------------------------------------------------------------------ charts
st.subheader("Plan health")
a, b = st.columns(2)
with a:
    pm = plan_mix(df)
    f = px.bar(pm, x="project", y="count", color="state", barmode="stack", text="count",
               color_discrete_map={"Confirmed": "#1d4ed8", "Planned": "#93c5fd"},
               title="Confirmed vs planned activities")
    f.update_layout(height=360, legend_title=None, xaxis_title=None, yaxis_title="Activities",
                    margin=dict(t=50, b=10), bargap=0.45)
    st.plotly_chart(f, width="stretch", config={"displayModeBar": False})
with b:
    sm = status_mix(df, today)
    order = [v[0] for v in HEALTH.values()]
    f = px.bar(sm, x="project", y="count", color="bucket", barmode="stack", text="count",
               category_orders={"bucket": order},
               color_discrete_map={v[0]: v[1] for v in HEALTH.values()},
               title=f"Deadline status on {today:%d/%m}")
    f.update_layout(height=360, legend_title=None, xaxis_title=None, yaxis_title="Activities",
                    margin=dict(t=50, b=10), bargap=0.45)
    st.plotly_chart(f, width="stretch", config={"displayModeBar": False})

st.subheader("Workload per person / company")
wl = weekly_load(df, assignments_df())
if wl.empty:
    st.info("No dated activities to show.")
else:
    groups = sorted(g for g in wl["group"].unique() if g)
    sel_g = st.multiselect("Groups", groups, default=groups) if groups else []
    w = wl[wl["group"].isin(sel_g)] if sel_g else wl
    piv = w.pivot_table(index="resource", columns="week", values="days", aggfunc="sum", fill_value=0)
    piv = piv.loc[piv.sum(axis=1).sort_values().index]
    xlab = [f"{d:%d/%m}" for d in piv.columns]
    f = go.Figure(go.Heatmap(z=piv.values, x=xlab, y=piv.index, colorscale="YlOrRd", zmin=0,
                             text=piv.values, texttemplate="%{text}",
                             hovertemplate="%{y}<br>week of %{x}: %{z} activity-days<extra></extra>",
                             colorbar=dict(title="days")))
    wk = today - timedelta(days=today.weekday())
    if wk in list(piv.columns):
        i = list(piv.columns).index(wk)
        f.add_shape(type="rect", x0=i - .5, x1=i + .5, y0=-.5, y1=len(piv) - .5,
                    line=dict(color="#e00000", width=3), fillcolor="rgba(0,0,0,0)")
    f.update_layout(height=max(300, 34 * len(piv) + 90), margin=dict(t=10, b=10), xaxis_title="Week starting",
                    yaxis_title=None)
    st.plotly_chart(f, width="stretch", config={"displayModeBar": False})
    st.caption("Activity-days = working days an activity is scheduled, summed per week. "
               "More than 5 means the person has parallel activities. Red line = week of the selected date.")

st.subheader("How updates reach the plan")
c1, c2 = st.columns(2)
with c1:
    ib = intake_by_channel()
    if ib.empty:
        st.info("Nothing received yet.")
    else:
        ib = ib.assign(channel=ib["channel"].map(lambda c: CHANNEL.get(c, c)))
        f = px.bar(ib, x="channel", y="items", color="status", text="items", title="Received items by channel")
        f.update_layout(height=340, legend_title=None, xaxis_title=None, margin=dict(t=50, b=10), bargap=0.45)
        f.update_yaxes(dtick=1)
        st.plotly_chart(f, width="stretch", config={"displayModeBar": False})
with c2:
    ca = change_activity()
    if ca.empty:
        st.info("No approved changes yet.")
    else:
        ca = ca.assign(channel=ca["channel"].map(lambda c: CHANNEL.get(c, c)),
                       day=pd.to_datetime(ca["day"]).dt.strftime("%d/%m"))
        f = px.bar(ca, x="day", y="changes", color="channel", title="Approved changes per day")
        f.update_layout(height=340, legend_title=None, xaxis_title=None, margin=dict(t=50, b=10), bargap=0.45)
        st.plotly_chart(f, width="stretch", config={"displayModeBar": False})
