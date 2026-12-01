import streamlit as st

from datetime import date

import importlib

import core.gantt
import core.resource_gantt
from core.clock import plan_date

# Always use the latest chart code (avoids stale modules while the app keeps running)
importlib.reload(core.gantt)
importlib.reload(core.resource_gantt)
from core.gantt import build_gantt
from core.repo import assignments_df, dependencies_df, resource_order, tasks_df
from core.resource_gantt import build_resource_gantt_html
from views.common import project_filter

ids, colors, projects = project_filter()
today = date.today()       # real current date -> red line
selected = plan_date()     # date chosen in the sidebar -> blue dashed line

st.title("Tasks & Gantt")

df = tasks_df(ids)
deps = dependencies_df()
assign = assignments_df()

f1, f2 = st.columns(2)
resources = sorted(assign["resource"].unique())
pick_res = f1.multiselect("Resource", resources)
locs = f2.multiselect("Location", sorted(df["location"].unique()))
if locs:
    df = df[df["location"].isin(locs)]
if pick_res:
    assign = assign[assign["resource"].isin(pick_res)]
    df = df[df["id"].isin(assign["task_id"])]

tab_res, tab_act, tab_list = st.tabs(["Resource Gantt (client view)", "Activity timeline", "Task list"])

with tab_res:
    st.caption("Light bar = activity · dark bar = milestone / meeting · dashed border = planned · "
               "solid border = fixed (confirmed) · grey = weekend · red line = today · blue dashed line = selected date. Hover a bar for details.")
    order = [k for k in resource_order() if not pick_res or k[1] in pick_res]
    page, height = build_resource_gantt_html(df, assign, [p for p in projects if p["id"] in ids], today, order,
                                             selected=selected)
    if hasattr(st, "iframe"):
        st.iframe(page, height=min(height, 1400))
    else:  # older Streamlit
        import streamlit.components.v1 as components
        components.html(page, height=min(height, 1400), scrolling=True)

with tab_act:
    st.caption("Hatched bar = planned · solid bar = fixed · ◆ milestone · red line = today · blue dashed = selected date")
    show_deps = st.toggle("Show dependencies", value=True)
    st.plotly_chart(build_gantt(df, deps, colors, today=today, show_deps=show_deps, selected=selected), width="stretch")

with tab_list:
    res_by_task = assign.groupby("task_id")["resource"].apply(lambda s: ", ".join(s)).to_dict()
    view = df.assign(resources=df["id"].map(res_by_task).fillna(""))
    st.dataframe(
        view[["code", "project", "title", "status", "plan_state", "is_milestone", "start_date", "due_date",
              "progress", "resources", "location"]],
        hide_index=True, width="stretch",
        column_config={"progress": st.column_config.ProgressColumn("progress", min_value=0, max_value=100,
                                                                   format="%d%%")},
    )
