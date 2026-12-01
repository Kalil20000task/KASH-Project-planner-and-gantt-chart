"""Outlook mailbox sync (Microsoft Graph) with a fake Graph API - no network, no Microsoft account.
Run:  python -m tests.test_outlook_graph
"""
import base64
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp()).as_posix()}/test.db"
os.environ["AI_MODE"] = "mock"
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from core import outlook_graph as og  # noqa: E402
from core.db import ChangeProposal, SessionLocal, SourceItem, Task  # noqa: E402
from data.seed import seed  # noqa: E402

OK = []


def check(name, cond, detail=""):
    print(("PASS " if bool(cond) else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""))
    OK.append(bool(cond))


seed(reset=True)

MESSAGES = [
    {"id": "AAA1", "internetMessageId": "<m1@example.com>", "subject": "Cloud environment setup confirmed",
     "from": {"emailAddress": {"name": "Luca Bassi", "address": "luca.bassi@medlink-example.it"}},
     "receivedDateTime": "2026-11-10T09:00:00Z", "hasAttachments": False, "webLink": "https://outlook/1",
     "body": {"contentType": "html",
              "content": "<p>Hi Marco, we confirm <b>Cloud environment setup</b> from 16/11 to 20/11.</p>"}},
    {"id": "AAA2", "internetMessageId": "<m2@example.com>", "subject": "Notes from the SAL",
     "from": {"emailAddress": {"name": "Silvia Marini", "address": "silvia.marini@hospital-example.it"}},
     "receivedDateTime": "2026-11-10T10:30:00Z", "hasAttachments": True, "webLink": "https://outlook/2",
     "body": {"contentType": "text", "content": "See attached notes."}},
]
ATTACHMENTS = {"AAA2": [
    {"@odata.type": "#microsoft.graph.fileAttachment", "name": "notes.txt", "contentType": "text/plain", "size": 80,
     "contentBytes": base64.b64encode(b'"LIS server provisioning" is blocked until 18/11.').decode()},
    {"@odata.type": "#microsoft.graph.referenceAttachment", "name": "cloud-link"},
]}
calls = []


def fake_get(url, token, params=None):
    calls.append((url, params))
    assert token == "fake-token"
    if url.endswith("/attachments"):
        return {"value": ATTACHMENTS.get(url.split("/messages/")[1].split("/")[0], [])}
    if "/mailFolders/" in url:
        return {"value": MESSAGES}
    raise AssertionError(url)


since = datetime(2026, 11, 9, tzinfo=timezone.utc)
res = og.fetch_new(since=since, get=fake_get, token="fake-token")
check("Graph: both emails processed", len(res) == 2 and all(r["proposal_id"] for r in res), res)
check("Graph: date filter sent to Graph", "receivedDateTime ge 2026-11-09T00:00:00Z" in calls[0][1]["$filter"])
check("Graph: attachments only fetched when the email has some",
      sum(1 for u, _ in calls if u.endswith("/attachments")) == 1)
with SessionLocal() as s:
    items = s.scalars(select(SourceItem).where(SourceItem.source_type == "outlook_graph")).all()
    check("Graph: stored as Outlook mailbox items with sender", len(items) == 2 and "Luca Bassi" in items[0].sender)
    check("Graph: HTML body converted to text", "<b>" not in items[0].content and "Cloud environment setup" in items[0].content)
    check("Graph: file attachment text included, cloud links skipped",
          "blocked until 18/11" in items[1].content and "cloud-link" not in items[1].content)
    cloud = next(t for t in s.scalars(select(Task)) if t.title == "Cloud environment setup")
    check("Graph: plan NOT changed before approval", cloud.start_date.isoformat() == "2026-11-12")
    check("Graph: proposals waiting for review",
          s.scalars(select(ChangeProposal).where(ChangeProposal.status == "pending")).all())

res2 = og.fetch_new(since=since, get=fake_get, token="fake-token")
check("Graph: same emails are never processed twice", all(r["duplicate"] for r in res2), res2)
from core.clock import get_setting  # noqa: E402
check("Graph: last sync moved to the newest email", get_setting(og.STATE_KEY).startswith("2026-11-10T10:30"))

og.SUBJECT_TAG = "[KASH]"
check("Graph: subject tag filter", og.list_messages(since, get=fake_get, token="fake-token") == [])

print(f"\n{sum(OK)}/{len(OK)} checks passed")
sys.exit(0 if all(OK) else 1)
