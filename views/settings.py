import streamlit as st

from core import config

st.title("Settings & integrations")
st.caption("Secrets are read from the .env file and are never displayed.")

rows = [
    ("Database", config.db_backend(), True),
    ("OpenAI API key", "configured" if config.OPENAI_API_KEY else "missing - add OPENAI_API_KEY to .env",
     bool(config.OPENAI_API_KEY)),
    ("AI mode", f"{config.AI_MODE}  (model: {config.OPENAI_MODEL})", True),
    ("Microsoft 365 (Graph)", "configured" if config.ms365_configured() else "not configured - see INTEGRATIONS.md (other channels still work)",
     config.ms365_configured()),
]
for name, value, ok in rows:
    st.markdown(f"{'🟢' if ok else '🟠'} **{name}:** {value}")

st.divider()
st.subheader("OpenAI API key")
st.caption("Paste your key (starts with sk-). It is saved only in the local .env file and never shown again.")
with st.form("key_form", clear_on_submit=True):
    new_key = st.text_input("API key", type="password", placeholder="sk-...")
    if st.form_submit_button("Save key", type="primary") and new_key.strip():
        if not new_key.strip().startswith("sk-"):
            st.error("That does not look like an OpenAI key (it should start with sk-).")
        else:
            config.save_openai_key(new_key)
            result = config.test_openai_key()
            if result == "ok":
                st.success(f"Key saved and verified. AI mode: {config.AI_MODE}, model {config.OPENAI_MODEL}.")
            else:
                st.warning(f"Key saved, but the test call failed: {result}")
if config.OPENAI_API_KEY and st.button("Test key"):
    r = config.test_openai_key()
    st.success("Key works.") if r == "ok" else st.error(r)

st.divider()
st.subheader("Integrations (Outlook / Teams / automatic mode)")
st.markdown("Start the integration service in a **second terminal**: `python run_api.py`. "
            "See **INTEGRATIONS.md** in the project folder for the Outlook and Teams setup.")
import os as _os
_tok = _os.getenv("KASH_API_TOKEN") or ""
if not _tok:
    from dotenv import dotenv_values
    _tok = (dotenv_values(config.BASE_DIR / ".env").get("KASH_API_TOKEN") or "")
with st.expander("API token for the Outlook add-in"):
    if _tok:
        st.code(_tok)
        st.caption("Paste it once in the add-in under 'Connection settings'. Keep it private.")
    else:
        st.info("Not created yet - it is generated the first time you run `python run_api.py`.")
st.caption("Automatic mode: drop exported emails (.eml) with voice messages, or audio files, into the "
           "**inbox_drop** folder while run_api.py is running - they are transcribed, archived and turned into "
           "proposals automatically.")

st.divider()
st.subheader("Demo data")
st.caption("Deletes all tasks, proposals and history, then reloads the baseline Excel from the project folder.")
if st.button("Reset and reload baseline", type="secondary"):
    from data.seed import seed
    seed(reset=True)
    st.success("Baseline reloaded. Open Tasks & Gantt.")
