from datetime import timedelta

import streamlit as st

from core.clock import plan_date
from core.repo import kpis, recent_changes, sal_df, tasks_df
from views.common import STATUS_LABEL, project_filter

ids, colors, projects = project_filter()
today = plan_date()

st.title("Dashboard")
k = kpis(ids, today)
c = st.columns(5)
c[0].metric("Tasks", k["total"])
c[1].metric("Overall progress", f"{k['progress']}%")
c[2].metric("Overdue", k["overdue"])
c[3].metric("Pending proposals", k["pending"])
c[4].metric("Applied changes", k["applied"])

st.subheader("Projects")
df = tasks_df(ids)
for p in [p for p in projects if p["id"] in ids]:
    pt = df[df["project_id"] == p["id"]]
    w = pt["effort_days"].fillna(1).clip(lower=1)
    prog = int((pt["progress"] * w).sum() / w.sum()) if len(pt) else 0
    with st.container(border=True):
        a, b = st.columns([3, 2])
        a.markdown(f"<span style='color:{p['color']}'>■</span> **{p['code']} - {p['name']}**", unsafe_allow_html=True)
        a.caption(p["description"])
        a.caption(f"{p['start_date']:%d %b %Y} → {p['end_date']:%d %b %Y}")
        b.progress(prog / 100, text=f"{prog}% complete")
        counts = pt["status"].value_counts()
        b.caption(" · ".join(f"{STATUS_LABEL[s]}: {counts.get(s, 0)}" for s in STATUS_LABEL))

left, right = st.columns(2)
with left:
    st.subheader("Upcoming deadlines (30 days)")
    up = df[(df["due_date"] >= today) & (df["due_date"] <= today + timedelta(days=30)) & (df["status"] != "done")]
    st.dataframe(up.sort_values("due_date")[["code", "title", "due_date", "assignee", "plan_state"]],
                 hide_index=True, width="stretch")
    st.subheader("Overdue")
    od = df[(df["due_date"] < today) & (df["status"] != "done")]
    if od.empty:
        st.success("Nothing overdue.")
    else:
        st.dataframe(od[["code", "title", "due_date", "status", "assignee"]], hide_index=True, width="stretch")
with right:
    st.subheader("Latest SAL notes")
    st.dataframe(sal_df(ids).head(8), hide_index=True, width="stretch")
    st.subheader("Recent approved changes")
    rc = recent_changes()
    if rc.empty:
        st.info("No approved changes yet - import something in Inbox / Import.")
    else:
        st.dataframe(rc, hide_index=True, width="stretch")
