"""'Now' date for the plan. The client's sheets are dated (e.g. 'baseline al 02.11'), so the demo uses a
configurable plan date instead of the computer clock. Order: sidebar choice > DB setting > today."""
from __future__ import annotations

from datetime import date

from core.db import AppSetting, SessionLocal, session_scope


def get_setting(key: str, default: str = "") -> str:
    with SessionLocal() as s:
        row = s.get(AppSetting, key)
        return row.value if row else default


def set_setting(key: str, value: str) -> None:
    with session_scope() as s:
        row = s.get(AppSetting, key)
        if row:
            row.value = value
        else:
            s.add(AppSetting(key=key, value=value))


def plan_date() -> date:
    try:
        import streamlit as st
        if "plan_date" in st.session_state and st.session_state["plan_date"]:
            return st.session_state["plan_date"]
    except Exception:
        pass
    v = get_setting("plan_date")
    return date.fromisoformat(v) if v else date.today()
