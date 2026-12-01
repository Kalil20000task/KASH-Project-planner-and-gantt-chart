import pandas as pd
import streamlit as st
from sqlalchemy import select

from core import config
from core.apply import ValidationError, apply_decision, record_failure, reject_proposal
from core.db import ChangeProposal, SessionLocal, SourceItem, Task
from views.common import project_filter

project_filter()
st.title("Review changes")

with SessionLocal() as s:
    pending = list(s.scalars(select(ChangeProposal).where(ChangeProposal.status == "pending")
                             .order_by(ChangeProposal.id.desc())))
    if not pending:
        st.info("No proposals waiting for review. Import something in **Inbox / Import**.")
        st.stop()
    labels = {p.id: f"#{p.id} · {p.created_at:%d/%m %H:%M} · {p.summary[:90]}" for p in pending}
    default = st.session_state.get("open_proposal")
    ids = list(labels)
    pid = st.selectbox("Pending proposal", ids, index=ids.index(default) if default in ids else 0,
                       format_func=labels.get)
    p = s.get(ChangeProposal, pid)
    src = s.get(SourceItem, p.source_item_id)
    tasks = {t.id: t for t in s.scalars(select(Task))}
    rows = []
    for c in p.changes:
        if c.decision != "pending":
            continue
        t = tasks.get(c.task_id)
        if c.op == "create_task":
            d = c.payload or {}
            res = ", ".join(r[1] if isinstance(r, (list, tuple)) else str(r) for r in d.get("resources", []))
            target = f"NEW · {d.get('project_code', '?')}"
            current = ""
            proposed = f"{d.get('title')} | {d.get('start_date')} → {d.get('due_date')} | {d.get('plan_state')}" \
                       f"{' | milestone' if d.get('is_milestone') else ''} | {res}"
        elif c.op == "add_sal_entry":
            d = c.payload or {}
            target, current = (t.code if t else "SAL"), ""
            proposed = f"SAL {d.get('meeting_date') or ''} {d.get('company', '')}: {d.get('note', '')}"
        else:
            target = f"{t.code} · {t.title[:40]}" if t else "?"
            current, proposed = c.old_value or "", c.new_value or ""
        low_conf = c.confidence < 0.6 or c.is_inference or bool(c.error)
        rows.append(dict(approve=not low_conf, id=c.id, op=c.op, task=target, field=c.field or "",
                         current=current, proposed=proposed, confidence=round(c.confidence, 2),
                         inference=c.is_inference, reason=c.reason, evidence=c.evidence, problem=c.error))

st.subheader("Source")
with st.container(border=True):
    st.markdown(f"**{src.source_type}** · {src.source_ref or ''} · {src.sender or ''} · imported {src.received_at:%d/%m/%Y %H:%M}")
    if src.subject:
        st.markdown(f"**Subject:** {src.subject}")
    if src.content:
        with st.expander("Original content", expanded=src.source_type not in ("xlsx_gantt",)):
            st.text(src.content[:8000])
    st.caption(f"Analysed by: {p.model}")

st.subheader("Summary")
st.write(p.summary or "-")
a = p.analysis or {}
c1, c2, c3 = st.columns(3)
with c1:
    st.markdown("**Decisions found**")
    decisions = a.get("decisions") or []
    if not decisions:
        st.caption("None")
    for d in decisions:
        if isinstance(d, dict):
            kind = "explicit" if d.get("explicit") else "inferred"
            st.markdown(f"- {d.get('text', '')}  \n  _{kind}: “{d.get('evidence', '')}”_")
        else:
            st.markdown(f"- {d}")
with c2:
    st.markdown("**Questions / unclear points**")
    questions = a.get("questions") or []
    if not questions:
        st.caption("None")
    for q in questions:
        st.warning(q)
with c3:
    st.markdown("**Conflicts / warnings**")
    conflicts = a.get("conflicts") or []
    if not conflicts:
        st.caption("None")
    for q in conflicts:
        st.error(q)

st.subheader(f"Proposed changes ({len(rows)})")
st.caption("Tick the changes to approve. You can edit the **proposed** value before approving "
           "(dates yyyy-mm-dd). Low-confidence, inferred or problematic changes start unticked.")
if not rows:
    st.info("This proposal contains no changes.")
df = pd.DataFrame(rows)
sel_all = st.toggle("Select all", value=False)
if sel_all and not df.empty:
    df["approve"] = df["problem"] == ""
edited = st.data_editor(
    df, hide_index=True, width="stretch", key=f"ed_{pid}_{sel_all}",
    disabled=[c for c in df.columns if c not in ("approve", "proposed")],
    column_config={"approve": st.column_config.CheckboxColumn("✓"),
                   "confidence": st.column_config.ProgressColumn("conf.", min_value=0, max_value=1, format="%.2f"),
                   "evidence": st.column_config.TextColumn(width="large"),
                   "proposed": st.column_config.TextColumn(width="medium")},
) if not df.empty else df

reviewer = st.text_input("Reviewer", value=config.DEFAULT_REVIEWER)
comment = st.text_input("Comment (optional)")
b1, b2, _ = st.columns([1, 1, 3])
if b1.button(f"Apply {int(edited['approve'].sum()) if not edited.empty else 0} approved change(s)", type="primary",
             disabled=edited.empty or not edited["approve"].any()):
    approved = [int(i) for i in edited.loc[edited["approve"], "id"]]
    edits = {int(r["id"]): r["proposed"] for _, r in edited.iterrows()
             if r["op"] == "update_task" and r["proposed"] != df.loc[df["id"] == r["id"], "proposed"].iloc[0]}
    try:
        res = apply_decision(pid, approved, reviewer, edits, comment)
        st.session_state.pop("open_proposal", None)
        st.success(f"Applied {res['applied']} change(s), rejected {res['rejected']}. The Gantt is updated.")
        st.page_link("views/tasks_gantt.py", label="Open Tasks & Gantt →", icon="📊")
    except ValidationError as e:
        record_failure(pid, str(e), reviewer)
        st.error(str(e))
if b2.button("Reject whole proposal"):
    reject_proposal(pid, reviewer, comment)
    st.session_state.pop("open_proposal", None)
    st.info("Proposal rejected. The plan was not changed.")
    st.rerun()
