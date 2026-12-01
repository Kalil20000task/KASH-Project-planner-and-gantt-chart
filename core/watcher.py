"""Automatic mode: watch a folder for new emails / voice messages and process them without clicks.

Demo stand-in for the Microsoft Graph mailbox watcher: export an email (.eml) from Outlook, or drop a voice
message file, into the watched folder. Every email WITH a voice/audio attachment (and every loose audio file)
is acquired, transcribed, archived and turned into a proposal for review. Emails without audio are skipped
unless WATCH_ALL_EMAILS=true. Processed files move to processed/ (or skipped/ / failed/).

Run alone:   python -m core.watcher        (the API server also starts it automatically)
"""
from __future__ import annotations

import os
import threading
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path

from core import config
from core.ingest import AUDIO_TYPES
from core.pipeline import Attachment, html_to_text, process

WATCH_DIR = Path(os.getenv("WATCH_FOLDER") or (config.BASE_DIR / "inbox_drop"))
WATCH_ALL = (os.getenv("WATCH_ALL_EMAILS") or "").lower() in ("1", "true", "yes")
AUTO_OPERATION = os.getenv("AUTO_OPERATION", "analyze")  # analyze | transcribe | archive
LOG: list[str] = []  # last events, shown in the app


def _log(msg: str) -> None:
    line = time.strftime("%H:%M:%S ") + msg
    LOG.append(line)
    del LOG[:-50]
    print("[watcher]", line, flush=True)


def parse_eml(data: bytes) -> dict:
    msg = BytesParser(policy=policy.default).parsebytes(data)
    body_part = msg.get_body(preferencelist=("plain", "html"))
    body = body_part.get_content() if body_part else ""
    if body_part is not None and body_part.get_content_type() == "text/html":
        body = html_to_text(body)
    atts = []
    for part in msg.iter_attachments():
        payload = part.get_payload(decode=True)
        if payload:
            atts.append(Attachment(name=part.get_filename() or "attachment", data=payload,
                                   content_type=part.get_content_type()))
    return dict(subject=str(msg.get("subject", "")), sender=str(msg.get("from", "")), received=str(msg.get("date", "")),
                external_id=str(msg.get("message-id", "")).strip("<> "), body=body, attachments=atts)


def _move(path: Path, sub: str) -> None:
    dest = WATCH_DIR / sub
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / path.name
    i = 1
    while target.exists():
        target = dest / f"{path.stem}_{i}{path.suffix}"
        i += 1
    path.replace(target)


def process_file(path: Path) -> None:
    ext = path.suffix.lower()
    data = path.read_bytes()
    if ext == ".eml":
        m = parse_eml(data)
        has_audio = any(Path(a.name).suffix.lower() in AUDIO_TYPES or a.content_type.startswith("audio/")
                        for a in m["attachments"])
        if not has_audio and not WATCH_ALL:
            _log(f"skipped (no voice message): {path.name}")
            _move(path, "skipped")
            return
        r = process(operation=AUTO_OPERATION, channel="auto_email", subject=m["subject"], sender=m["sender"],
                    body=m["body"], attachments=m["attachments"], external_id=m["external_id"] or path.name,
                    received=m["received"])
    elif ext in AUDIO_TYPES:
        r = process(operation=AUTO_OPERATION, channel="auto_voice", subject=path.name,
                    attachments=[Attachment(path.name, data)], external_id=f"file:{path.name}:{len(data)}")
    else:
        return
    _log(f"{path.name}: {r.message}" + (f" | errors: {'; '.join(r.errors)}" if r.errors else ""))
    _move(path, "failed" if (r.errors and not r.proposal_id and not r.transcripts) else "processed")


def scan_once() -> int:
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in sorted(WATCH_DIR.iterdir()):
        if p.is_file() and (p.suffix.lower() == ".eml" or p.suffix.lower() in AUDIO_TYPES):
            if time.time() - p.stat().st_mtime < 2:  # still being written
                continue
            try:
                process_file(p)
            except Exception as e:  # never stop the loop
                _log(f"{p.name}: ERROR {e}")
                _move(p, "failed")
            n += 1
    return n


def scan_teams_once() -> int:
    """Teams messages written by the 'Send to KASH' Teams Workflow into the synced OneDrive folder."""
    from core.teams_drop import TEAMS_DIR, process_teams_file
    if TEAMS_DIR is None or not TEAMS_DIR.is_dir():
        return 0
    n = 0
    for p in sorted(TEAMS_DIR.glob("*.txt")):
        if time.time() - p.stat().st_mtime < 2:  # OneDrive still writing
            continue
        try:
            r = process_teams_file(p)
            if r is None:
                continue  # not a KASH file: leave it alone
            _log(f"Teams {p.name}: {r.message}" + (f" | errors: {'; '.join(r.errors)}" if r.errors else ""))
            dest = TEAMS_DIR / ("failed" if (r.errors and not r.proposal_id) else "processed")
        except Exception as e:  # never stop the loop
            _log(f"Teams {p.name}: ERROR {e}")
            dest = TEAMS_DIR / "failed"
        dest.mkdir(exist_ok=True)
        target = dest / p.name
        if target.exists():
            target = dest / f"{p.stem}_{int(time.time())}{p.suffix}"
        p.replace(target)
        n += 1
    return n


def run_forever(interval: float = 5.0) -> None:
    from core.teams_drop import TEAMS_DIR
    _log(f"watching {WATCH_DIR} (operation={AUTO_OPERATION}, all emails={WATCH_ALL})")
    if TEAMS_DIR:
        _log(f"watching Teams folder {TEAMS_DIR}" + ("" if TEAMS_DIR.is_dir() else " (NOT FOUND - check TEAMS_FOLDER)"))
    from core import outlook_graph
    graph_on = outlook_graph.AUTO_SYNC and outlook_graph.is_configured()
    if graph_on:
        _log(f"Outlook mailbox sync every {outlook_graph.POLL_SECONDS}s (folder={outlook_graph.FOLDER})")
    last_graph = 0.0
    while True:
        scan_once()
        scan_teams_once()
        if graph_on and time.time() - last_graph >= outlook_graph.POLL_SECONDS:
            last_graph = time.time()
            scan_outlook_once()
        time.sleep(interval)


def scan_outlook_once() -> int:
    """Microsoft Graph mailbox: new emails -> proposals (see core/outlook_graph.py)."""
    from core import outlook_graph
    try:
        if not outlook_graph.signed_in_account():
            return 0
        results = outlook_graph.fetch_new(operation=AUTO_OPERATION)
    except Exception as e:  # never stop the loop
        _log(f"Outlook sync: ERROR {str(e)[:200]}")
        return 0
    fresh = [r for r in results if not r["duplicate"]]
    for r in fresh:
        _log(f"Outlook '{r['subject'][:60]}': {r['message']}")
    return len(fresh)


def start_background() -> threading.Thread:
    t = threading.Thread(target=run_forever, name="kash-watcher", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    from core.db import init_db
    init_db()
    run_forever()
