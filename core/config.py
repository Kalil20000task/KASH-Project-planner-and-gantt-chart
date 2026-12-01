"""Central configuration. All secrets come from environment variables / .env (never hardcoded)."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _get(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


# Database: empty -> local SQLite file. Set to a Supabase/Postgres URL to switch.
DATABASE_URL = _get("DATABASE_URL") or f"sqlite:///{(BASE_DIR / 'data' / 'kash.db').as_posix()}"

# AI
OPENAI_API_KEY = _get("OPENAI_API_KEY")
OPENAI_MODEL = _get("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_TRANSCRIBE_MODEL = _get("OPENAI_TRANSCRIBE_MODEL", "whisper-1")
# AI_MODE: "openai" (needs key) or "mock" (offline demo / tests). Defaults to mock when no key.
AI_MODE = _get("AI_MODE") or ("openai" if OPENAI_API_KEY else "mock")

# Demo identity of the reviewer (single-user hackathon demo)
DEFAULT_REVIEWER = _get("DEFAULT_REVIEWER", "Project Manager")

# Microsoft 365 (Outlook mailbox sync via Microsoft Graph) - ids only, no secrets
MS_TENANT_ID = _get("MS_TENANT_ID")
MS_CLIENT_ID = _get("MS_CLIENT_ID")


def db_backend() -> str:
    return "SQLite (local)" if DATABASE_URL.startswith("sqlite") else "PostgreSQL / Supabase"


def ms365_configured() -> bool:
    return bool(MS_CLIENT_ID)  # tenant is optional ("common" = any Microsoft account)


def save_openai_key(key: str) -> None:
    """Write the key into .env (creating the line if needed) and activate it for the running app.
    The key is never logged or displayed."""
    global OPENAI_API_KEY, AI_MODE
    key = key.strip().strip('"').strip("'")
    env = BASE_DIR / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    out, done = [], False
    for line in lines:
        if line.strip().startswith("OPENAI_API_KEY="):
            if not done:
                out.append(f"OPENAI_API_KEY={key}")
                done = True
            continue
        out.append(line)
    if not done:
        out.insert(0, f"OPENAI_API_KEY={key}")
    env.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.environ["OPENAI_API_KEY"] = key
    OPENAI_API_KEY = key
    if (os.getenv("AI_MODE") or "").strip() != "mock":
        AI_MODE = "openai"


def test_openai_key() -> str:
    """Cheap call to verify the key. Returns 'ok' or an error message."""
    try:
        from openai import OpenAI
        OpenAI(api_key=OPENAI_API_KEY).models.retrieve(OPENAI_MODEL)
        return "ok"
    except Exception as e:  # do not echo the key
        return f"{type(e).__name__}: {str(e)[:200]}"


# ------------------------------------------------------------------ integrations (API, Outlook, Teams)
APP_URL = _get("APP_URL", "http://localhost:8501")          # Streamlit app (for links in replies)
API_PORT = int(_get("API_PORT", "3000"))
MS_BOT_APP_ID = _get("MS_BOT_APP_ID")                        # Teams bot (Azure Bot) app id


def ensure_api_token() -> str:
    """Shared secret used by the Outlook add-in / scripts to call the API. Generated once into .env."""
    import secrets
    tok = _get("KASH_API_TOKEN")
    if tok:
        return tok
    tok = secrets.token_urlsafe(24)
    env = BASE_DIR / ".env"
    text = env.read_text(encoding="utf-8") if env.exists() else ""
    env.write_text(text.rstrip("\n") + f"\nKASH_API_TOKEN={tok}\n", encoding="utf-8")
    os.environ["KASH_API_TOKEN"] = tok
    return tok
