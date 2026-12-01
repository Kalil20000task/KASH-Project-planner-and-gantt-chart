import pandas as pd
import streamlit as st
from sqlalchemy import select

from core.db import Approval, AuditLog, ChangeProposal, SessionLocal, SourceItem, Task
from views.common import project_filter

project_filter()
st.title("History")

with SessionLocal() as s:
    codes = {t.id: f"{t.code} · {t.title[:40]}" for t in s.scalars(select(Task))}
    sources = {x.id: f"{x.source_type}: {x.source_ref or x.subject}" for x in s.scalars(select(SourceItem))}
    logs = [dict(when=l.created_at, status=l.status, action=l.action, task=codes.get(l.task_id, ""), field=l.field,
                 old=l.old_value, new=l.new_value, by=l.actor, proposal=l.proposal_id,
                 source=sources.get(l.source_item_id, ""), detail=l.detail)
            for l in s.scalars(select(AuditLog).order_by(AuditLog.id.desc()))]
    props = [dict(id=p.id, created=p.created_at, status=p.status, source=sources.get(p.source_item_id, ""),
                  model=p.model, changes=len(p.changes), summary=p.summary)
             for p in s.scalars(select(ChangeProposal).order_by(ChangeProposal.id.desc()))]
    approvals = [dict(proposal=a.proposal_id, reviewer=a.reviewer, decision=a.decision, at=a.decided_at,
                      approved=len(a.approved_change_ids or []), rejected=len(a.rejected_change_ids or []),
                      comment=a.comment) for a in s.scalars(select(Approval).order_by(Approval.id.desc()))]

tab1, tab2, tab3 = st.tabs(["Change log", "Proposals", "Approvals"])
with tab1:
    df = pd.DataFrame(logs)
    if df.empty:
        st.info("No changes yet.")
    else:
        f1, f2 = st.columns(2)
        st_f = f1.multiselect("Status", sorted(df["status"].unique()), default=["applied"]
                              if "applied" in set(df["status"]) else None)
        task_f = f2.selectbox("Task", ["(all)"] + sorted(x for x in df["task"].unique() if x))
        if st_f:
            df = df[df["status"].isin(st_f)]
        if task_f != "(all)":
            df = df[df["task"] == task_f]
        st.dataframe(df, hide_index=True, width="stretch")
with tab2:
    st.dataframe(pd.DataFrame(props), hide_index=True, width="stretch")
with tab3:
    st.dataframe(pd.DataFrame(approvals), hide_index=True, width="stretch")
