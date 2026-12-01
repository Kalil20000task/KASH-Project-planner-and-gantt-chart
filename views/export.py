from datetime import date, datetime

import streamlit as st

from core.clock import plan_date
from core.export import build_workbook
from core.repo import kpis
from views.common import project_filter

ids, colors, projects = project_filter()

st.title("Export to Excel")
st.caption("Downloads the **current approved plan**. Proposals still waiting for review are not included.")

k = kpis(ids, plan_date())
c = st.columns(3)
c[0].metric("Activities", k["total"])
c[1].metric("Pending proposals (excluded)", k["pending"])
c[2].metric("Applied changes in history", k["applied"])

st.markdown("""
**The workbook contains**
- **Overview** - one line per project (dates, confirmed / planned, done, overdue)
- **Gantt** - same layout as your Excel: people as rows, one column per day, light = activity, dark = meeting,
  dashed border = planned, solid = confirmed, grey = weekend, red day = today, blue day = selected date
- **Activities** - full list with dates, status, people, location and notes
- **SAL** - progress-meeting notes
- **History** - every approved change: old value, new value, who approved, source email
""")

if st.button("Prepare Excel file", type="primary"):
    with st.spinner("Building workbook…"):
        data = build_workbook(ids, today=date.today(), selected=plan_date())
    st.download_button("⬇️ Download KASH plan (.xlsx)", data,
                       file_name=f"KASH_plan_{datetime.now():%Y%m%d_%H%M}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.success("Ready - click the download button.")
