"""Everything that arrived in KASH (Outlook button, Teams, watched folder, uploads, pasted text),
including items that were only archived or transcribed."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy import select

from core import config
from core.db import ChangeProposal, SessionLocal, SourceItem
from views.common import project_filter

project_filter()
st.title("Received items")
st.caption("All emails, messages, files and voice messages received by KASH - including those only archived.")

CHANNEL_LABEL = {"outlook": "Outlook button", "outlook_graph": "Outlook mailbox (auto)", "outlook_graph_audio": "Outlook mailbox (voice)", "outlook_audio": "Outlook (voice)", "teams": "Teams",
                 "auto_email": "Automatic (email)", "auto_voice": "Automatic (voice)", "auto_email_audio": "Automatic (voice)",
                 "xlsx_gantt": "Excel Gantt", "email": "Email (upload)", "text": "Text", "pdf": "PDF", "docx": "Word",
                 "audio": "Audio", "xlsx": "Excel", "teams_audio": "Teams (voice)"}

with SessionLocal() as s:
    props = {}
    for p in s.scalars(select(ChangeProposal)):
        props.setdefault(p.source_item_id, []).append(f"#{p.id} ({p.status})")
    items = list(s.scalars(select(SourceItem).order_by(SourceItem.id.desc())))
    rows = [dict(id=i.id, received=i.received_at, channel=CHANNEL_LABEL.get(i.source_type, i.source_type),
                 operation=(i.meta or {}).get("operation", ""), subject=i.subject or i.source_ref, sender=i.sender,
                 status=i.status, attachments=", ".join((i.meta or {}).get("attachments", []) or []),
                 proposals=", ".join(props.get(i.id, []))) for i in items]
    detail = {i.id: dict(content=i.content, meta=i.meta or {}, type=i.source_type) for i in items}

df = pd.DataFrame(rows)
if df.empty:
    st.info("Nothing received yet. Use the Outlook button, the Inbox / Import page or the inbox_drop folder.")
    st.stop()

c1, c2, c3 = st.columns(3)
ch = c1.multiselect("Channel", sorted(df["channel"].unique()))
stt = c2.multiselect("Status", sorted(df["status"].unique()))
q = c3.text_input("Search subject / sender")
if ch:
    df = df[df["channel"].isin(ch)]
if stt:
    df = df[df["status"].isin(stt)]
if q:
    df = df[df["subject"].str.contains(q, case=False, na=False) | df["sender"].str.contains(q, case=False, na=False)]

m1, m2, m3 = st.columns(3)
m1.metric("Received", len(df))
m2.metric("Archived only", int((df["status"] == "archived").sum()))
m3.metric("Turned into proposals", int((df["proposals"] != "").sum()))

st.dataframe(df, hide_index=True, width="stretch",
             column_config={"received": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})

st.subheader("Open an item")
pick = st.selectbox("Item", df["id"].tolist(),
                    format_func=lambda i: f"#{i} · {df.loc[df['id'] == i, 'subject'].iloc[0]}")
d = detail[pick]
meta = d["meta"]
with st.container(border=True):
    st.markdown(f"**{meta.get('subject') or ''}**  \nFrom: {meta.get('sender') or '-'} · channel: {d['type']} · "
                f"operation: {meta.get('operation') or '-'}")
    if meta.get("web_link"):
        st.markdown(f"[Open original]({meta['web_link']})")
    st.text(d["content"][:10000] if d["content"] else "(no text)")
    folder = config.BASE_DIR / "data" / "archive" / f"source_{pick:05d}"
    if folder.exists():
        st.markdown("**Archived files**")
        for f in sorted(folder.iterdir()):
            st.download_button(f"⬇️ {f.name}", f.read_bytes(), file_name=f.name, key=f"dl_{pick}_{f.name}")
    with st.expander("Technical details"):
        st.code(json.dumps(meta, ensure_ascii=False, indent=2, default=str), language="json")
