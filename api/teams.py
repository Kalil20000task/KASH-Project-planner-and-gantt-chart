"""Microsoft Teams 'Send to KASH' message action (messaging extension, action command on messages).

Teams sends an invoke activity 'composeExtension/submitAction' to /api/teams/messages with the selected
message in value.messagePayload and the chosen operation in value.data. We verify the Bot Framework JWT,
run the shared pipeline and answer with a short confirmation card.

Needs (from the organisation's Azure / Teams admin):
  - an Azure Bot resource (or Teams Developer Portal bot) -> MS_BOT_APP_ID in .env
  - the bot's messaging endpoint = https://<public tunnel>/api/teams/messages
  - the Teams app package (addins/teams) uploaded as a custom app
"""
from __future__ import annotations

import jwt
from jwt import PyJWKClient

from core import config
from core.pipeline import OPERATIONS, html_to_text, process

# Teams (Bot Connector) signs its calls with Bot Framework keys. Single-tenant bots - the only kind that can be
# created since July 2025 - may also receive Entra ID (Azure AD) signed tokens, so both key sets are accepted.
JWKS_URLS = ["https://login.botframework.com/v1/.well-known/keys",
             "https://login.microsoftonline.com/common/discovery/v2.0/keys"]
ISSUERS = {"https://api.botframework.com"}
_jwks: dict[str, PyJWKClient] = {}


def _signing_key(token: str):
    last = None
    for url in JWKS_URLS:
        try:
            client = _jwks.setdefault(url, PyJWKClient(url))
            return client.get_signing_key_from_jwt(token).key
        except Exception as e:  # key id not in this set -> try the next one
            last = e
    raise ValueError(f"signing key not found ({last})")


def verify_bot_token(authorization: str) -> dict:
    """Check signature, expiry, audience (= our bot id) and issuer of the token Teams sends."""
    if not authorization.lower().startswith("bearer "):
        raise ValueError("no bearer token")
    token = authorization.split(" ", 1)[1]
    claims = jwt.decode(token, _signing_key(token), algorithms=["RS256"], audience=config.MS_BOT_APP_ID,
                        leeway=300, options={"verify_iss": False})
    iss = claims.get("iss", "")
    tenant = config.MS_TENANT_ID
    ok = iss in ISSUERS or (tenant and iss in (f"https://sts.windows.net/{tenant}/",
                                                f"https://login.microsoftonline.com/{tenant}/v2.0"))
    if not ok:
        raise ValueError(f"untrusted issuer {iss}")
    return claims


def _card(text: str) -> dict:
    return {"composeExtension": {"type": "message", "text": text}}


def handle_activity(activity: dict) -> dict:
    if activity.get("type") != "invoke":
        return {}
    name = activity.get("name", "")
    value = activity.get("value") or {}
    if name != "composeExtension/submitAction":
        return {}
    op = (value.get("data") or {}).get("operation") or "analyze"
    if op not in OPERATIONS:
        op = "analyze"
    msg = value.get("messagePayload") or {}
    body = msg.get("body") or {}
    text = html_to_text(body.get("content", "")) if body.get("contentType") == "html" else body.get("content", "")
    sender = (((msg.get("from") or {}).get("user") or {}).get("displayName")) or ""
    attachments_note = [a.get("name", "") for a in msg.get("attachments") or [] if a.get("name")]
    if attachments_note:
        text += "\n\n[Teams attachments not downloaded in this version: " + ", ".join(attachments_note) + "]"
    r = process(operation=op, channel="teams", subject=(msg.get("subject") or "Teams message")[:200], sender=sender,
                body=text, external_id=f"teams:{msg.get('id', '')}", received=msg.get("createdDateTime", ""),
                web_link=msg.get("linkToMessage", ""))
    return _card(f"KASH: {r.message}" + (f" Review: {config.APP_URL}/review" if r.proposal_id else ""))
