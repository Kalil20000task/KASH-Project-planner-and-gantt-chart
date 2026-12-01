"""Shared UI helpers."""
import streamlit as st

from core.clock import get_setting
from core.repo import list_projects

STATUS_LABEL = {"not_started": "Not started", "in_progress": "In progress", "blocked": "Blocked", "done": "Done"}


def project_filter(key: str = "proj_filter") -> tuple[list[int], dict[str, str], list[dict]]:
    """Sidebar project multiselect + plan date. Returns (selected ids, colour map by code, all projects)."""
    from datetime import date
    projects = list_projects()
    by_label = {f"{p['code']} - {p['name']}": p for p in projects}
    with st.sidebar:
        chosen = st.multiselect("Projects", list(by_label), default=list(by_label), key=key)
        saved = get_setting("plan_date")
        default = date.fromisoformat(saved) if saved else date.today()
        st.date_input("Selected date (blue line)", value=default, key="plan_date", format="DD/MM/YYYY")
    ids = [by_label[c]["id"] for c in chosen] or [p["id"] for p in projects]
    colors = {p["code"]: p["color"] for p in projects}
    return ids, colors, projects
