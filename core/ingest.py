"""Unified ingestion: every input (pasted text, email, PDF, DOCX, Excel, audio) becomes one SourceItem
with normalised text. All sources then go through the same analysis -> proposal workflow."""
from __future__ import annotations

import hashlib
import io
import re
from datetime import datetime
from email import policy
from email.parser import BytesParser
from pathlib import Path

from core import config
from core.db import SourceItem, session_scope

TEXT_TYPES = {".txt", ".md", ".csv"}
AUDIO_TYPES = {".mp3", ".wav", ".m4a", ".mp4", ".mpeg", ".mpga", ".webm", ".ogg"}
SUPPORTED = sorted(TEXT_TYPES | AUDIO_TYPES | {".pdf", ".docx", ".xlsx", ".eml"})
MAX_AUDIO_MB = 25  # OpenAI transcription upload limit


class IngestError(Exception):
    pass


def _hash(kind: str, content: bytes | str) -> str:
    b = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(kind.encode() + b"|" + b).hexdigest()


def _parse_email_text(text: str) -> dict:
    """Pull Subject/From/Date headers out of a pasted or .txt email, if present."""
    meta = {}
    for key in ("subject", "oggetto", "from", "da", "date", "data"):
        m = re.search(rf"^{key}\s*:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
        if m:
            meta.setdefault({"oggetto": "subject", "da": "from", "data": "date"}.get(key, key), m.group(1).strip())
    return meta


def extract_text(filename: str, data: bytes) -> tuple[str, str, dict]:
    """Returns (source_type, text, metadata). Raises IngestError for unreadable / unsupported files."""
    ext = Path(filename).suffix.lower()
    if ext in TEXT_TYPES:
        for enc in ("utf-8", "cp1252", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        return "email" if _parse_email_text(text) else "text", text, _parse_email_text(text)
    if ext == ".eml":
        msg = BytesParser(policy=policy.default).parsebytes(data)
        body = msg.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body else ""
        meta = {"subject": msg.get("subject", ""), "from": msg.get("from", ""), "date": msg.get("date", "")}
        return "email", text, meta
    if ext == ".pdf":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception as e:
            raise IngestError(f"Could not read PDF: {e}")
        if not text.strip():
            raise IngestError("The PDF has no extractable text (probably a scan). OCR is not supported yet.")
        return "pdf", text, {"pages": len(reader.pages)}
    if ext == ".docx":
        import docx
        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "docx", "\n".join(parts), {}
    if ext == ".xlsx":
        return "xlsx", "", {}  # handled by excel_diff (Gantt) or flattened by caller
    if ext in AUDIO_TYPES:
        mb = len(data) / 1e6
        if mb > MAX_AUDIO_MB:
            raise IngestError(f"Audio file is {mb:.0f} MB; the transcription limit is {MAX_AUDIO_MB} MB. "
                              "Split or compress it first.")
        return "audio", transcribe(filename, data), {"size_mb": round(mb, 1)}
    raise IngestError(f"Unsupported file type '{ext}'. Supported: {', '.join(SUPPORTED)}")


def transcribe(filename: str, data: bytes) -> str:
    if config.AI_MODE != "openai" or not config.OPENAI_API_KEY:
        raise IngestError("Audio needs the OpenAI API (set OPENAI_API_KEY in .env). In mock mode, paste the "
                          "meeting notes as text instead.")
    from openai import OpenAI
    client = OpenAI(api_key=config.OPENAI_API_KEY)
    r = client.audio.transcriptions.create(model=config.OPENAI_TRANSCRIBE_MODEL, file=(filename, data))
    return r.text


def xlsx_to_text(data: bytes, max_rows: int = 400) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    lines = []
    for ws in wb:
        lines.append(f"# Sheet {ws.title}")
        for row in ws.iter_rows(values_only=True, max_row=max_rows):
            vals = [str(v) for v in row if v not in (None, "")]
            if vals:
                lines.append(" | ".join(vals))
    return "\n".join(lines)


def save_source(source_type: str, text: str, *, source_ref: str = "", sender: str = "", subject: str = "",
                project_id: int | None = None, meta: dict | None = None, raw: bytes | None = None) -> tuple[int, bool]:
    """Store a SourceItem. Returns (id, is_duplicate). Duplicate = same type + same content already imported."""
    h = _hash(source_type, raw if raw is not None else text)
    with session_scope() as s:
        existing = s.query(SourceItem).filter_by(content_hash=h).first()
        if existing:
            return existing.id, True
        item = SourceItem(source_type=source_type, source_ref=source_ref[:300], sender=sender[:200],
                          subject=subject[:300], content=text, content_hash=h, project_id=project_id,
                          meta=meta or {}, received_at=datetime.utcnow().replace(microsecond=0))
        s.add(item)
        s.flush()
        return item.id, False
