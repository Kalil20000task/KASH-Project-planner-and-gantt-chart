"""Offline checks for the Teams 'Send to KASH' action (no Microsoft account needed).
Simulates what Teams sends to /api/teams/messages and checks the token rules.
Run:  python -m tests.test_teams
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp()).as_posix()}/test.db"
os.environ["AI_MODE"] = "mock"
BOT = "11111111-2222-3333-4444-555555555555"
os.environ["MS_BOT_APP_ID"] = BOT
sys.path.insert(0, str(ROOT))

import jwt  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from sqlalchemy import select  # noqa: E402

from api import teams  # noqa: E402
from core.db import ChangeProposal, SessionLocal, SourceItem  # noqa: E402
from data.seed import seed  # noqa: E402

OK = []


def check(name, cond, detail=""):
    print(("PASS " if bool(cond) else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""))
    OK.append(bool(cond))


seed(reset=True)

# ---- token checks with a local test key standing in for Microsoft's key
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
teams._signing_key = lambda token: key.public_key()


def token(**over):
    claims = dict(iss="https://api.botframework.com", aud=BOT, exp=int(time.time()) + 600, nbf=int(time.time()) - 5)
    claims.update(over)
    return "Bearer " + jwt.encode(claims, key, algorithm="RS256")


def rejected(auth):
    try:
        teams.verify_bot_token(auth)
        return False
    except Exception:
        return True


check("Token: valid Bot Framework token accepted", not rejected(token()))
check("Token: missing token rejected", rejected(""))
check("Token: token for another bot rejected", rejected(token(aud="99999999-0000-0000-0000-000000000000")))
check("Token: expired token rejected", rejected(token(exp=int(time.time()) - 3600)))
check("Token: unknown issuer rejected", rejected(token(iss="https://evil.example.com")))
other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
forged = "Bearer " + jwt.encode(dict(iss="https://api.botframework.com", aud=BOT, exp=int(time.time()) + 600),
                                other, algorithm="RS256")
check("Token: token signed with a different key rejected", rejected(forged))

# ---- the message action itself
activity = {
    "type": "invoke", "name": "composeExtension/submitAction",
    "value": {
        "commandId": "sendToKash", "commandContext": "message", "data": {"operation": "analyze"},
        "messagePayload": {
            "id": "1729600000000", "createdDateTime": "2026-10-22T09:15:00Z",
            "linkToMessage": "https://teams.microsoft.com/l/message/demo",
            "from": {"user": {"displayName": "Silvia Marini"}},
            "body": {"contentType": "html",
                     "content": "<p>Hi, we confirm the activity <b>Cloud environment setup</b> "
                                "from 16/11 to 20/11.</p>"},
        },
    },
}
r = teams.handle_activity(activity)
text = r.get("composeExtension", {}).get("text", "")
check("Action: Teams gets a confirmation message back", text.startswith("KASH:"), r)
with SessionLocal() as s:
    src = s.scalars(select(SourceItem).where(SourceItem.source_type == "teams")).all()
    props = s.scalars(select(ChangeProposal)).all()
check("Action: message archived as a Teams item (sender kept)", len(src) == 1 and src[0].sender == "Silvia Marini")
check("Action: a proposal is waiting for review (plan not changed)", len(props) == 1 and props[0].status == "pending")
r2 = teams.handle_activity(activity)
with SessionLocal() as s:
    n = len(s.scalars(select(SourceItem).where(SourceItem.source_type == "teams")).all())
check("Action: sending the same message twice is not duplicated", n == 1, r2)
check("Action: other Teams events are ignored", teams.handle_activity({"type": "message", "text": "hi"}) == {})

# ---- Teams Workflow route (no bot): file in the synced OneDrive folder
import importlib  # noqa: E402

folder = Path(tempfile.mkdtemp())
os.environ["TEAMS_FOLDER"] = str(folder)
from core import teams_drop, watcher  # noqa: E402
importlib.reload(teams_drop)
(folder / "teams_42.txt").write_text(
    "KASH-TEAMS\nFrom: Giulia Conti\nDate: 2026-10-22T10:00:00Z\nLink: https://teams.microsoft.com/l/message/42\n"
    "Id: 42\nOperation: analyze\n---\n<p>Confermiamo <b>Installazione hardware server</b> dal 16/11 al 18/11.</p>",
    encoding="utf-8")
(folder / "notes.txt").write_text("just a personal note", encoding="utf-8")
old = time.time() - 10
for f in folder.iterdir():
    os.utime(f, (old, old))
n = watcher.scan_teams_once()
with SessionLocal() as s:
    src = s.scalars(select(SourceItem).where(SourceItem.sender == "Giulia Conti")).all()
check("Workflow: Teams file picked up and archived", n == 1 and len(src) == 1 and src[0].source_type == "teams")
check("Workflow: processed file moved to processed/", (folder / "processed" / "teams_42.txt").exists())
check("Workflow: unrelated files are left alone", (folder / "notes.txt").exists())
check("Workflow: parser ignores files without the KASH-TEAMS marker",
      teams_drop.parse_teams_file("hello") is None)

print(f"\n{sum(OK)}/{len(OK)} checks passed")
sys.exit(0 if all(OK) else 1)
