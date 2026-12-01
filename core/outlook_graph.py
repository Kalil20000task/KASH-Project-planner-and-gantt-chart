"""Outlook mailbox connector (Microsoft Graph) - reads new emails automatically and turns them into proposals.

How it works
    1. Sign in once with the device-code flow (delegated permission Mail.Read, read-only). The token is cached
       in data/msal_cache.json (git-ignored) and refreshed silently afterwards.
    2. fetch_new() lists recent messages of one mail folder, downloads their attachments and sends each email
       through the same pipeline as every other channel (text + attachments -> AI analysis -> proposal).
    3. Every message is processed once (de-duplicated by its internetMessageId). Nothing changes the plan
       until a person approves the proposal in "Review changes".

Configuration (.env)
    MS_CLIENT_ID          Application (client) id of an Entra ID app registration ("public client" flows allowed,
                          delegated permission Mail.Read). Required.
    MS_TENANT_ID          Your tenant id, or empty / "common" to also allow personal outlook.com accounts.
    OUTLOOK_FOLDER        Mail folder to read: inbox (default), or a well-known name / folder id.
    OUTLOOK_SUBJECT_TAG   Only emails whose subject contains this text (e.g. "[KASH]"). Empty = all emails.
    OUTLOOK_LOOKBACK_DAYS How far back the first sync looks (default 3).
    OUTLOOK_AUTO_SYNC     true = the API service (python run_api.py) polls the mailbox automatically.
    OUTLOOK_POLL_SECONDS  Polling interval for automatic sync (default 120).
"""
from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from core import config

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Mail.Read"]
CACHE_FILE = Path(os.getenv("MSAL_CACHE_FILE") or (config.BASE_DIR / "data" / "msal_cache.json"))
STATE_KEY = "outlook_last_sync"
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


FOLDER = _env("OUTLOOK_FOLDER", "inbox")
SUBJECT_TAG = _env("OUTLOOK_SUBJECT_TAG")
LOOKBACK_DAYS = int(_env("OUTLOOK_LOOKBACK_DAYS", "3"))
AUTO_SYNC = _env("OUTLOOK_AUTO_SYNC").lower() in ("1", "true", "yes")
POLL_SECONDS = int(_env("OUTLOOK_POLL_SECONDS", "120"))


class GraphError(RuntimeError):
    pass


# ------------------------------------------------------------------ authentication (MSAL, device code)
def is_configured() -> bool:
    return bool(config.MS_CLIENT_ID)


def _authority() -> str:
    return f"https://login.microsoftonline.com/{config.MS_TENANT_ID or 'common'}"


def _app():
    import msal
    cache = msal.SerializableTokenCache()
    if CACHE_FILE.exists():
        cache.deserialize(CACHE_FILE.read_text(encoding="utf-8"))
    try:
        app = msal.PublicClientApplication(config.MS_CLIENT_ID, authority=_authority(), token_cache=cache)
    except Exception as e:  # e.g. offline, proxy, wrong tenant id
        raise GraphError(f"Cannot reach Microsoft sign-in ({type(e).__name__}). Check the internet connection "
                         "and MS_TENANT_ID.") from e
    return app, cache


def _save(cache) -> None:
    if cache.has_state_changed:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(cache.serialize(), encoding="utf-8")


def signed_in_account() -> str | None:
    """Account name from the local token cache (no network call)."""
    if not is_configured() or not CACHE_FILE.exists():
        return None
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    accounts = list((data.get("Account") or {}).values())
    return accounts[0].get("username") if accounts else None


def start_device_login() -> dict:
    """Step 1: returns {'user_code', 'verification_uri', 'message', ...}. Show the message to the user."""
    app, _ = _app()
    flow = app.initiate_device_flow(scopes=SCOPES)
    if "user_code" not in flow:
        raise GraphError(flow.get("error_description") or "Could not start the Microsoft sign-in.")
    return flow


def finish_device_login(flow: dict) -> str:
    """Step 2: blocks until the user has entered the code (or the code expires). Returns the account name."""
    app, cache = _app()
    result = app.acquire_token_by_device_flow(flow)
    _save(cache)
    if "access_token" not in result:
        raise GraphError(result.get("error_description") or "Sign-in was not completed.")
    return (result.get("id_token_claims") or {}).get("preferred_username", "signed in")


def sign_out() -> None:
    if CACHE_FILE.exists():
        CACHE_FILE.unlink()


def _token() -> str:
    app, cache = _app()
    accounts = app.get_accounts()
    if not accounts:
        raise GraphError("Not signed in to Outlook - connect the mailbox first (Inbox / Import -> Microsoft 365).")
    result = app.acquire_token_silent(SCOPES, account=accounts[0])
    _save(cache)
    if not result or "access_token" not in result:
        raise GraphError("The Outlook sign-in has expired - connect the mailbox again.")
    return result["access_token"]


# ------------------------------------------------------------------ Graph calls
def _default_get(url: str, token: str, params: dict | None = None) -> dict:
    import requests
    r = requests.get(url, headers={"Authorization": f"Bearer {token}", "Prefer": 'outlook.body-content-type="text"'},
                     params=params, timeout=30)
    if r.status_code >= 400:
        raise GraphError(f"Microsoft Graph {r.status_code}: {r.text[:300]}")
    return r.json()


def list_messages(since: datetime, *, get: Callable = _default_get, token: str | None = None) -> list[dict]:
    token = token or _token()
    params = {
        "$filter": f"receivedDateTime ge {since.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "$orderby": "receivedDateTime asc",
        "$top": "50",
        "$select": "id,internetMessageId,subject,from,receivedDateTime,body,hasAttachments,webLink",
    }
    url = f"{GRAPH}/me/mailFolders/{FOLDER}/messages"
    out: list[dict] = []
    while url and len(out) < 200:
        page = get(url, token, params)
        out += page.get("value", [])
        url, params = page.get("@odata.nextLink"), None
    if SUBJECT_TAG:
        out = [m for m in out if SUBJECT_TAG.lower() in (m.get("subject") or "").lower()]
    return out


def list_attachments(message_id: str, *, get: Callable = _default_get, token: str | None = None) -> list:
    from core.pipeline import Attachment
    token = token or _token()
    page = get(f"{GRAPH}/me/messages/{message_id}/attachments", token, None)
    atts = []
    for a in page.get("value", []):
        if a.get("@odata.type") != "#microsoft.graph.fileAttachment" or not a.get("contentBytes"):
            continue  # skip item / reference (cloud link) attachments
        if (a.get("size") or 0) > MAX_ATTACHMENT_BYTES:
            continue
        atts.append(Attachment(name=a.get("name") or "attachment", data=base64.b64decode(a["contentBytes"]),
                               content_type=a.get("contentType") or ""))
    return atts


# ------------------------------------------------------------------ sync
def _last_sync() -> datetime:
    from core.clock import get_setting
    v = get_setting(STATE_KEY)
    if v:
        return datetime.fromisoformat(v)
    return datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)


def _set_last_sync(dt: datetime) -> None:
    from core.clock import set_setting
    set_setting(STATE_KEY, dt.astimezone(timezone.utc).isoformat())


def fetch_new(*, operation: str = "analyze", since: datetime | None = None, get: Callable = _default_get,
              token: str | None = None) -> list[dict]:
    """Read new emails and send each one through the pipeline. Returns one result line per email."""
    from core.pipeline import html_to_text, process
    token = token or _token()
    start = since or _last_sync()
    msgs = list_messages(start, get=get, token=token)
    results = []
    newest = start
    for m in msgs:
        body = (m.get("body") or {})
        text = body.get("content") or ""
        if body.get("contentType", "").lower() == "html":
            text = html_to_text(text)
        sender = ((m.get("from") or {}).get("emailAddress") or {})
        sender_txt = f"{sender.get('name', '')} <{sender.get('address', '')}>".strip()
        atts = list_attachments(m["id"], get=get, token=token) if m.get("hasAttachments") else []
        r = process(operation=operation, channel="outlook_graph", subject=m.get("subject") or "",
                    sender=sender_txt, body=text, attachments=atts,
                    external_id=m.get("internetMessageId") or m["id"], received=m.get("receivedDateTime", ""),
                    web_link=m.get("webLink", ""))
        results.append(dict(subject=m.get("subject") or "(no subject)", sender=sender_txt,
                            received=m.get("receivedDateTime", ""), proposal_id=r.proposal_id,
                            duplicate=r.duplicate, message=r.message, errors=r.errors))
        try:
            got = datetime.fromisoformat(m["receivedDateTime"].replace("Z", "+00:00"))
            newest = max(newest, got)
        except (KeyError, ValueError):
            pass
    _set_last_sync(newest)
    return results


def sync_status() -> dict:
    from core.clock import get_setting
    return dict(configured=is_configured(), account=signed_in_account() if is_configured() else None,
                last_sync=get_setting(STATE_KEY) or None, folder=FOLDER, subject_tag=SUBJECT_TAG,
                auto_sync=AUTO_SYNC, poll_seconds=POLL_SECONDS)


if __name__ == "__main__":  # quick manual run:  python -m core.outlook_graph
    from core.db import init_db
    init_db()
    if not signed_in_account():
        flow = start_device_login()
        print(flow["message"])
        print("Signed in as", finish_device_login(flow))
    print(json.dumps(fetch_new(), indent=2, default=str))
