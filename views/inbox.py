from pathlib import Path

import streamlit as st

from core import config
from core.ai import analyze
from core.clock import plan_date
from core.excel_diff import diff_workbook, is_gantt_workbook
from core.ingest import SUPPORTED, IngestError, extract_text, save_source, xlsx_to_text
from core.proposals import create_proposal
from views.common import project_filter

ids, colors, projects = project_filter()

st.title("Inbox / Import")
st.caption(f"Every input becomes a **proposal** to review - nothing changes the plan until you approve it. "
           f"AI mode: **{config.AI_MODE}**")


def run_analysis(source_type: str, text: str, *, ref: str, meta: dict, raw: bytes | None = None,
                 gantt_bytes: bytes | None = None):
    sid, dup = save_source(source_type, text, source_ref=ref, sender=meta.get("from", ""),
                           subject=meta.get("subject", ""), meta=meta, raw=raw)
    if dup:
        from core.db import SessionLocal, SourceItem
        with SessionLocal() as db:
            already = db.get(SourceItem, sid).status == "analyzed"
        if already:
            st.warning(f"This content was already imported and analysed (source #{sid}). "
                       "Check **Review changes** / **History**.")
            return
        st.info(f"Retrying analysis of source #{sid} (the previous attempt did not finish).")
    with st.spinner("Analysing…"):
        try:
            if gantt_bytes is not None:
                summary, changes, analysis = diff_workbook(gantt_bytes, ref)
                model = "excel comparison (no AI)"
            else:
                summary, changes, analysis, model = analyze(text, meta=meta, today=plan_date(), project_ids=ids)
        except Exception as e:  # keep the source; report the failure (it can be retried)
            from core.db import SourceItem, session_scope
            with session_scope() as db:
                db.get(SourceItem, sid).status = "failed"
            msg = str(e)
            if "insufficient_quota" in msg or "credit" in msg.lower():
                st.error("OpenAI says the account has **no credits left**. Add credit at "
                         "https://platform.openai.com/settings/organization/billing, or set `AI_MODE=mock` "
                         "in .env to use the offline demo analysis.")
            else:
                st.error(f"Analysis failed: {msg[:500]}")
            return
    pid = create_proposal(sid, summary, changes, analysis, model)
    st.session_state["open_proposal"] = pid
    st.success(f"Proposal #{pid} created with {len(changes)} proposed change(s).")
    st.page_link("views/review.py", label="Open Review changes →", icon="✅")


tab_paste, tab_file, tab_samples, tab_ms = st.tabs(["Paste text", "Upload file", "Sample inputs", "Microsoft 365"])

with tab_paste:
    kind = st.radio("Type", ["email", "teams", "meeting notes", "text"], horizontal=True)
    subject = st.text_input("Subject / title (optional)")
    sender = st.text_input("From (optional)")
    text = st.text_area("Content", height=220, placeholder="Paste an email, a Teams message or meeting notes…")
    if st.button("Analyse", type="primary", disabled=not text.strip()):
        run_analysis(kind.replace(" ", "_"), text, ref=subject or kind, meta={"subject": subject, "from": sender})

with tab_file:
    up = st.file_uploader("Email (.eml/.txt), PDF, Word, Excel (Gantt update) or audio",
                          type=[e.lstrip(".") for e in SUPPORTED])
    if up is not None and st.button("Analyse file", type="primary"):
        data = up.getvalue()
        try:
            if up.name.lower().endswith(".xlsx") and is_gantt_workbook(data):
                st.info("Recognised a Gantt workbook - comparing it with the current plan.")
                run_analysis("xlsx_gantt", "", ref=up.name, meta={}, raw=data, gantt_bytes=data)
            else:
                if up.name.lower().endswith(".xlsx"):
                    stype, txt, meta = "xlsx", xlsx_to_text(data), {}
                else:
                    with st.spinner("Reading / transcribing…"):
                        stype, txt, meta = extract_text(up.name, data)
                if not txt.strip():
                    st.error("No text could be extracted from this file.")
                else:
                    with st.expander("Extracted text"):
                        st.text(txt[:5000])
                    run_analysis(stype, txt, ref=up.name, meta=meta, raw=data)
        except IngestError as e:
            st.error(str(e))

with tab_samples:
    folder = config.BASE_DIR / "samples"
    files = sorted(p for p in folder.glob("*") if p.is_file()) if folder.exists() else []
    xlsx = sorted(p for p in config.BASE_DIR.glob("*.xlsx") if "baseline" not in p.name.lower())
    options = {p.name: p for p in xlsx + files}
    if not options:
        st.info("No sample files found in the samples/ folder.")
    else:
        pick = st.selectbox("Sample", list(options))
        p: Path = options[pick]
        if p.suffix.lower() in (".txt", ".eml", ".md"):
            st.text(p.read_text(encoding="utf-8", errors="replace")[:3000])
        if st.button("Analyse sample", type="primary"):
            data = p.read_bytes()
            try:
                if p.suffix.lower() == ".xlsx" and is_gantt_workbook(data):
                    run_analysis("xlsx_gantt", "", ref=p.name, meta={}, raw=data, gantt_bytes=data)
                else:
                    stype, txt, meta = extract_text(p.name, data)
                    run_analysis(stype, txt, ref=p.name, meta=meta, raw=data)
            except IngestError as e:
                st.error(str(e))

with tab_ms:
    from core import outlook_graph as og
    st.markdown("**Outlook mailbox (automatic)** - KASH reads new emails from your mailbox through Microsoft Graph "
                "(read-only), and every email becomes a proposal in *Review changes*.")
    if not og.is_configured():
        st.warning("Not configured yet. Register an app in Microsoft Entra ID (free, 5 minutes), then set "
                   "`MS_CLIENT_ID` (and optionally `MS_TENANT_ID`) in `.env` and restart. "
                   "Step-by-step guide: **INTEGRATIONS.md -> Outlook mailbox sync**.")
    else:
        status = og.sync_status()
        if not status["account"]:
            st.info("Connect the mailbox once. You'll get a code to enter on microsoft.com/devicelogin.")
            if st.button("Connect Outlook", type="primary"):
                try:
                    st.session_state["ms_flow"] = og.start_device_login()
                except Exception as e:
                    st.error(str(e))
            flow = st.session_state.get("ms_flow")
            if flow:
                st.code(flow["user_code"], language=None)
                st.markdown(f"1. Open **{flow['verification_uri']}** and enter the code above.  \n"
                            "2. Sign in and accept the read-only *Mail.Read* permission.  \n"
                            "3. Come back and click **I've signed in**.")
                if st.button("I've signed in"):
                    with st.spinner("Waiting for Microsoft…"):
                        try:
                            who = og.finish_device_login(flow)
                            st.session_state.pop("ms_flow", None)
                            st.success(f"Connected as {who}.")
                            st.rerun()
                        except Exception as e:
                            st.error(str(e))
        else:
            c = st.columns(3)
            c[0].metric("Mailbox", status["account"])
            c[1].metric("Folder", status["folder"] + (f" · '{status['subject_tag']}'" if status["subject_tag"] else ""))
            c[2].metric("Last sync", (status["last_sync"] or "never")[:16].replace("T", " "))
            st.caption("Automatic sync: " + (f"**on**, every {status['poll_seconds']}s while `python run_api.py` runs"
                                             if status["auto_sync"] else "**off** (set `OUTLOOK_AUTO_SYNC=true`)"))
            col1, col2 = st.columns([1, 1])
            if col1.button("Fetch new emails now", type="primary"):
                with st.spinner("Reading the mailbox…"):
                    try:
                        res = og.fetch_new()
                        fresh = [r for r in res if not r["duplicate"]]
                        if not fresh:
                            st.info("No new emails since the last sync.")
                        for r in fresh:
                            (st.error if r["errors"] else st.success)(
                                f"**{r['subject']}** - {r['sender']}  \n{r['message']}"
                                + (f"  \nErrors: {'; '.join(r['errors'])}" if r["errors"] else ""))
                    except Exception as e:
                        st.error(str(e))
            if col2.button("Disconnect mailbox"):
                og.sign_out()
                st.rerun()
    st.divider()
    st.markdown("**Other channels** (work without a mailbox connection)  \n"
                "**Outlook button** - 'Send to KASH' on any opened email (add-in, see INTEGRATIONS.md).  \n"
                "**Teams button** - 'Send to KASH' in the ⋯ menu of a message (needs an Azure Bot id).  \n"
                "**Watched folder** - `.eml` / voice files dropped in `inbox_drop/` are processed by "
                "`python run_api.py` without clicks.")
