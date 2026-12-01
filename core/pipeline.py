"""One processing pipeline for every channel (Inbox page, Outlook add-in, Teams action, watched folder).

Operations:
    analyze     extract text (+ transcribe audio) -> archive -> AI/Excel analysis -> proposal for review
    archive     store the message and attachments only
    transcribe  transcribe audio attachments, store transcript + files, no proposal
    sal         like analyze, but hints the AI that the content is progress-meeting (SAL) notes

Nothing here changes the plan: at most a proposal is created, which a human must approve.
"""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from pathlib import Path

from core import config
from core.ingest import AUDIO_TYPES, IngestError, extract_text, save_source, xlsx_to_text

OPERATIONS = {"manual": "Enter / adjust details (editable form)",
              "analyze": "Analyse for the plan (create proposal)", "sal": "Add as SAL / meeting notes",
              "transcribe": "Transcribe audio and archive", "archive": "Archive only"}
ARCHIVE_DIR = config.BASE_DIR / "data" / "archive"


@dataclass
class Attachment:
    name: str
    data: bytes
    content_type: str = ""


@dataclass
class Result:
    source_id: int | None = None
    proposal_id: int | None = None
    duplicate: bool = False
    transcripts: list[str] = field(default_factory=list)
    archived: list[str] = field(default_factory=list)
    message: str = ""
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return dict(source_id=self.source_id, proposal_id=self.proposal_id, duplicate=self.duplicate,
                    transcripts=self.transcripts, archived=self.archived, message=self.message, errors=self.errors)


def decode_attachments(items: list[dict] | None) -> list[Attachment]:
    out = []
    for a in items or []:
        try:
            out.append(Attachment(name=a.get("name") or "attachment", data=base64.b64decode(a["content_base64"]),
                                  content_type=a.get("content_type", "")))
        except Exception:
            continue
    return out


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\- ]", "_", name)[:120] or "file"


def _is_audio(a: Attachment) -> bool:
    return Path(a.name).suffix.lower() in AUDIO_TYPES or a.content_type.startswith("audio/")


def html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&#39;", "'"), ("&quot;", '"')):
        text = text.replace(a, b)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def process(*, operation: str, channel: str, subject: str = "", sender: str = "", body: str = "",
            attachments: list[Attachment] | None = None, external_id: str = "", received: str = "",
            web_link: str = "", form: dict | None = None) -> Result:
    if operation not in OPERATIONS:
        raise ValueError(f"Unknown operation '{operation}'. Use one of {list(OPERATIONS)}")
    attachments = attachments or []
    res = Result()
    manual = None
    if operation == "manual":
        from core.manual import form_to_changes
        manual = form_to_changes(form or {}, who=sender, subject=subject)  # raises ValueError on bad input
    parts = []
    if body.strip():
        parts.append(body.strip())

    # attachments: transcribe audio, extract text from documents (Gantt Excel handled separately)
    gantt = None
    for a in attachments:
        ext = Path(a.name).suffix.lower()
        try:
            if _is_audio(a):
                if operation == "archive":
                    continue
                _, txt, _ = extract_text(a.name if ext in AUDIO_TYPES else a.name + ".mp3", a.data)
                res.transcripts.append(txt)
                parts.append(f"[Transcript of voice message '{a.name}']\n{txt}")
            elif ext == ".xlsx":
                from core.excel_diff import is_gantt_workbook
                if is_gantt_workbook(a.data):
                    gantt = a
                else:
                    parts.append(f"[Attachment {a.name}]\n{xlsx_to_text(a.data)}")
            elif ext in (".pdf", ".docx", ".txt", ".eml", ".md", ".csv"):
                _, txt, _ = extract_text(a.name, a.data)
                parts.append(f"[Attachment {a.name}]\n{txt}")
        except IngestError as e:
            res.errors.append(f"{a.name}: {e}")

    text = "\n\n".join(parts)
    meta = dict(channel=channel, operation=operation, external_id=external_id, received=received,
                web_link=web_link, attachments=[a.name for a in attachments], subject=subject, sender=sender)
    if form:
        meta["form"] = form
    dedupe_key = (f"{channel}:{external_id}:{operation}" if external_id else text + "|".join(a.name for a in attachments))
    if manual is not None:  # a person may correct and send the same email several times
        import json as _json
        dedupe_key += "|" + _json.dumps(form, sort_keys=True, default=str)
    sid, dup = save_source(channel if operation != "transcribe" else f"{channel}_audio", text,
                           source_ref=subject or (attachments[0].name if attachments else channel),
                           sender=sender, subject=subject, meta=meta, raw=dedupe_key.encode("utf-8"))
    res.source_id, res.duplicate = sid, dup
    if dup:
        from core.db import SessionLocal, SourceItem
        with SessionLocal() as s:
            prev = s.get(SourceItem, sid)
            retry = prev is not None and prev.status in ("failed", "new")
        if not retry:
            res.message = f"Already received (source #{sid}) - not processed twice."
            return res
        res.duplicate = False  # previous attempt failed -> process again

    # archive original attachments + transcript next to the source record
    folder = ARCHIVE_DIR / f"source_{sid:05d}"
    if attachments or res.transcripts:
        folder.mkdir(parents=True, exist_ok=True)
        for a in attachments:
            (folder / _safe(a.name)).write_bytes(a.data)
            res.archived.append(str((folder / _safe(a.name)).relative_to(config.BASE_DIR)))
        for i, t in enumerate(res.transcripts, 1):
            (folder / f"transcript_{i}.txt").write_text(t, encoding="utf-8")
            res.archived.append(str((folder / f"transcript_{i}.txt").relative_to(config.BASE_DIR)))

    if operation in ("archive", "transcribe"):
        _mark(sid, "archived")
        res.message = ("Archived." if operation == "archive" else
                       f"Transcribed {len(res.transcripts)} audio file(s) and archived.")
        return res

    # analyse -> proposal (human approval still required)
    from core.clock import plan_date
    from core.proposals import create_proposal
    try:
        if manual is not None:
            summary, changes = manual
            analysis, model = dict(decisions=[], questions=[], conflicts=[]), "manual entry (Outlook)"
        elif gantt is not None:
            from core.excel_diff import diff_workbook
            summary, changes, analysis = diff_workbook(gantt.data, gantt.name)
            model = "excel comparison (no AI)"
        else:
            if not text.strip():
                _mark(sid, "archived")
                res.message = "Nothing to analyse (no text) - archived."
                return res
            from core.ai import analyze
            hint = "\n\n(The sender marked this as SAL / progress-meeting notes.)" if operation == "sal" else ""
            summary, changes, analysis, model = analyze(text + hint, meta=meta, today=plan_date())
    except Exception as e:
        _mark(sid, "failed")
        res.errors.append(f"analysis failed: {str(e)[:300]}")
        res.message = "Saved, but the analysis failed - it can be retried from the Inbox page."
        return res
    res.proposal_id = create_proposal(sid, summary, changes, analysis, model)
    res.message = f"Proposal #{res.proposal_id} created with {len(changes)} change(s) - waiting for review."
    return res


def _mark(source_id: int, status: str) -> None:
    from core.db import SourceItem, session_scope
    with session_scope() as s:
        item = s.get(SourceItem, source_id)
        if item:
            item.status = status
