"""KASH ingest API - receives items from the Outlook add-in, the Teams action and (later) Microsoft Graph.

Run:  python run_api.py      (HTTPS on https://localhost:3000 when dev certificates are installed)

Endpoints
  GET  /api/health                 status (no auth)
  POST /api/ingest                 JSON item -> pipeline           (header X-KASH-Token required)
  GET  /api/watcher/log            last automatic-mode events       (header X-KASH-Token required)
  POST /api/teams/messages         Bot Framework endpoint for the Teams "Send to KASH" message action
  GET  /addin/...                  Outlook add-in files (task pane, icons)
"""
from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core import config
from core.db import init_db
from core.pipeline import OPERATIONS, decode_attachments, html_to_text, process

API_TOKEN = config.ensure_api_token()
MAX_BODY_MB = 40


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if (os.getenv("WATCHER_ENABLED", "true")).lower() in ("1", "true", "yes"):
        from core.watcher import start_background
        start_background()
    yield


app = FastAPI(title="KASH ingest API", lifespan=lifespan)


@app.middleware("http")
async def no_cache_addin(request: Request, call_next):
    """Outlook caches add-in pages aggressively - always serve the latest panel files."""
    response = await call_next(request)
    if request.url.path.startswith("/addin"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response

app.mount("/addin", StaticFiles(directory=str(config.BASE_DIR / "addins" / "outlook"), html=True), name="addin")


def require_token(x_kash_token: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_kash_token.encode(), API_TOKEN.encode()):
        raise HTTPException(status_code=401, detail="Missing or wrong X-KASH-Token")


class AttachmentIn(BaseModel):
    name: str
    content_base64: str
    content_type: str = ""


class IngestIn(BaseModel):
    operation: str = Field("analyze", description="|".join(OPERATIONS))
    channel: str = "api"
    subject: str = ""
    sender: str = ""
    body: str = ""
    body_is_html: bool = False
    external_id: str = ""
    received: str = ""
    web_link: str = ""
    attachments: list[AttachmentIn] = []
    form: dict | None = None


class SuggestIn(BaseModel):
    subject: str = ""
    body: str = ""


@app.get("/api/health")
def health():
    return {"status": "ok", "ai_mode": config.AI_MODE, "operations": OPERATIONS}


@app.post("/api/ingest", dependencies=[Depends(require_token)])
async def ingest(item: IngestIn, request: Request):
    if int(request.headers.get("content-length") or 0) > MAX_BODY_MB * 1e6:
        raise HTTPException(413, f"Request larger than {MAX_BODY_MB} MB")
    if item.operation not in OPERATIONS:
        raise HTTPException(400, f"operation must be one of {list(OPERATIONS)}")
    body = html_to_text(item.body) if item.body_is_html else item.body
    try:
        r = process(operation=item.operation, channel=item.channel[:30] or "api", subject=item.subject,
                    sender=item.sender, body=body,
                    attachments=decode_attachments([a.model_dump() for a in item.attachments]),
                    external_id=item.external_id, received=item.received, web_link=item.web_link, form=item.form)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return r.as_dict() | {"review_url": f"{config.APP_URL}/review"}


@app.get("/api/plan", dependencies=[Depends(require_token)])
def plan():
    """Projects, activities and people - used by the Outlook panel's editable form."""
    from core.manual import plan_catalog
    return plan_catalog()


@app.post("/api/suggest", dependencies=[Depends(require_token)])
def suggest(item: SuggestIn):
    """Pre-fill the editable form from the email text (AI if available, otherwise rules). Saves nothing."""
    from core.manual import suggest_form
    try:
        return suggest_form(item.subject, item.body)
    except Exception as e:
        return {"form": {}, "summary": "", "questions": [f"Automatic suggestion not available: {str(e)[:200]}"],
                "model": ""}


@app.get("/api/watcher/log", dependencies=[Depends(require_token)])
def watcher_log():
    from core.watcher import LOG, WATCH_DIR
    return {"folder": str(WATCH_DIR), "events": LOG[-50:]}


# ------------------------------------------------------------------ Microsoft Teams message action
@app.post("/api/teams/messages")
async def teams_messages(request: Request, authorization: str = Header(default="")):
    from api.teams import handle_activity, verify_bot_token
    if not config.MS_BOT_APP_ID:
        return JSONResponse({"error": "Teams bot not configured (MS_BOT_APP_ID missing)"}, status_code=503)
    try:
        verify_bot_token(authorization)
    except Exception as e:
        return JSONResponse({"error": f"unauthorized: {e}"}, status_code=401)
    activity = await request.json()
    return JSONResponse(handle_activity(activity))


@app.get("/", response_class=HTMLResponse)
def root():
    return ("<h3>KASH ingest API is running</h3><p>Outlook add-in: <a href='/addin/taskpane.html'>/addin/taskpane.html"
            "</a> · <a href='/docs'>API docs</a></p>")
