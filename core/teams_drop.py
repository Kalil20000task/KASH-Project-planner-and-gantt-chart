"""Teams 'Send to KASH' without a bot: a Teams Workflow (Power Automate) writes the selected message to a
OneDrive folder, OneDrive syncs it to this PC, and KASH picks it up here.

Why: custom Teams apps (bots) need IT approval in most organisations; Teams Workflows with the standard
Teams + OneDrive connectors usually do not. The message still goes through the same pipeline: archived,
analysed, and turned into a PROPOSAL that a person must approve. Nothing changes the plan by itself.

File format written by the workflow (plain text, any name ending in .txt, e.g. teams_<message id>.txt):

    KASH-TEAMS
    From: Silvia Marini
    Date: 2026-10-22T09:15:00Z
    Link: https://teams.microsoft.com/l/message/...
    Id: 1729600000000
    Operation: analyze            (optional: analyze | sal | archive)
    ---
    <message body, HTML or text>

Set TEAMS_FOLDER in .env to the synced OneDrive folder, e.g.
    TEAMS_FOLDER=C:/Users/<you>/OneDrive/KASH_teams
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from core.pipeline import OPERATIONS, html_to_text, process

MARKER = "KASH-TEAMS"
TEAMS_DIR = Path(os.getenv("TEAMS_FOLDER")) if os.getenv("TEAMS_FOLDER") else None


def parse_teams_file(text: str) -> dict | None:
    """Return the message fields, or None if the file is not a KASH Teams export."""
    text = text.lstrip("\ufeff")
    if not text.lstrip().startswith(MARKER):
        return None
    head, _, body = text.partition("\n---")
    fields = {}
    for line in head.splitlines()[1:]:
        k, sep, v = line.partition(":")
        if sep:
            fields[k.strip().lower()] = v.strip()
    body = body.lstrip("-").strip()
    if "<" in body and re.search(r"</?(p|div|br|span|b|i|a)\b", body, re.I):
        body = html_to_text(body)
    op = (fields.get("operation") or "analyze").lower()
    return dict(sender=fields.get("from", ""), received=fields.get("date", ""), link=fields.get("link", ""),
                id=fields.get("id", ""), subject=fields.get("subject") or "Teams message",
                operation=op if op in OPERATIONS else "analyze", body=body)


def process_teams_file(path: Path):
    m = parse_teams_file(path.read_text(encoding="utf-8", errors="replace"))
    if m is None:
        return None
    return process(operation=m["operation"], channel="teams", subject=m["subject"][:200], sender=m["sender"],
                   body=m["body"], external_id=f"teams:{m['id'] or path.name}", received=m["received"],
                   web_link=m["link"])
