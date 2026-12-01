"""KASH - AI project planning assistant.  Run:  streamlit run app.py"""
import streamlit as st

from core import config
from core.db import init_db
from data.seed import needs_reseed, seed, seed_if_empty

st.set_page_config(page_title="KASH Project Planner", page_icon="📅", layout="wide")


@st.cache_resource
def _bootstrap():
    init_db()
    seed_if_empty()
    return True


_bootstrap()
if needs_reseed():  # old demo data -> load the client's baseline Excel automatically
    seed(reset=True)
    st.cache_data.clear()

pages = {
    "Plan": [
        st.Page("views/dashboard.py", title="Dashboard", icon="🏠", default=True),
        st.Page("views/tasks_gantt.py", title="Tasks & Gantt", icon="📊"),
        st.Page("views/map_charts.py", title="Map & charts", icon="🗺️"),
    ],
    "Changes": [
        st.Page("views/inbox.py", title="Inbox / Import", icon="📥"),
        st.Page("views/received.py", title="Received items", icon="📨"),
        st.Page("views/review.py", title="Review changes", icon="✅"),
        st.Page("views/history.py", title="History", icon="🕘"),
    ],
    "Tools": [
        st.Page("views/export.py", title="Export", icon="⬇️"),
        st.Page("views/settings.py", title="Settings", icon="⚙️"),
    ],
}

with st.sidebar:
    st.markdown("### KASH Planner")
    st.caption(f"AI: **{config.AI_MODE}** · DB: **{config.db_backend()}**")

st.navigation(pages).run()
