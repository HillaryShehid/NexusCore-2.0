"""Chat document storage and real text extraction.

Supported files: PDF, DOCX, TXT, MD, CSV and JSON. The raw bytes are kept in
the local SQLite database (the same place as other chat uploads) together with
the extracted text. Only extracted text is given to the model. When
extraction fails the failure is reported plainly and the file is never
treated as read.
"""

from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import io
import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_DOCUMENT_CHARS = 8_000_000
MAX_CONTEXT_CHARS = 60_000

DOCUMENT_EXTENSIONS = {
    "pdf": ("pdf", "application/pdf"),
    "docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "txt": ("txt", "text/plain"),
    "md": ("md", "text/markdown"),
    "csv": ("csv", "text/csv"),
    "json": ("json", "application/json"),
}
DOCUMENT_MARKER = "[document attached]"
DOCUMENT_ONLY_PROMPT = "Read this file and tell me what matters in it."


class DocumentError(ValueError):
    """An honest, user-facing document failure."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_filename(name: str | None) -> str:
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = " ".join(base.split()).strip(" .")
    return cleaned[:160] or "document"


def document_kind(name: str, mime: str | None = None) -> str | None:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in DOCUMENT_EXTENSIONS:
        return ext
    mime = (mime or "").split(";", 1)[0].strip().lower()
    for kind, (_extension, expected) in DOCUMENT_EXTENSIONS.items():
        if mime == expected:
            return kind
    return None


def fmt_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def decode_data_url(data_url: str, declared_name: str = "") -> tuple[bytes, str, str]:
    """Decode a base64 document data URL into bytes, mime and clean name."""
    raw = (data_url or "").strip()
    if not raw.startswith("data:") or "," not in raw:
        raise DocumentError(
            "Attach the file as a data URL, for example data:text/plain;base64,..."
        )
    header, encoded = raw.split(",", 1)
    meta = header[5:]
    mime = meta.split(";", 1)[0].strip().lower() or "application/octet-stream"
    if ";base64" not in meta.lower():
        raise DocumentError("The file must be sent as base64 data.")
    if len(encoded) > MAX_DOCUMENT_CHARS:
        raise DocumentError("That file is larger than 5 MB.")
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise DocumentError("The file data could not be decoded.") from exc
    if not payload:
        raise DocumentError("That file is empty.")
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise DocumentError("That file is larger than 5 MB.")
    name = clean_filename(declared_name)
    return payload, mime, name


def _count_lines(text: str) -> int:
    return len(text.splitlines())


def extract_text(kind: str, payload: bytes) -> dict[str, Any]:
    """Extract text and a count for one document kind.

    Returns {"text", "count", "count_unit", "pages", "rows"}.
    Raises DocumentError with a plain reason on any failure.
    """
    if kind == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise DocumentError("PDF reading is not available on this server.") from exc
        try:
            reader = PdfReader(io.BytesIO(payload))
            if getattr(reader, "is_encrypted", False):
                try:
                    unlocked = reader.decrypt("")
                except Exception as exc:  # noqa: BLE001
                    raise DocumentError("This PDF is locked and cannot be opened.") from exc
                if not unlocked:
                    raise DocumentError("This PDF is locked and cannot be opened.")
            pages = []
            for page in reader.pages:
                try:
                    pages.append(page.extract_text() or "")
                except Exception:  # noqa: BLE001 - one bad page does not hide the rest
                    pages.append("")
        except DocumentError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DocumentError("This PDF is broken or not a valid PDF.") from exc
        text = "\n\n".join(page.strip() for page in pages if page.strip()).strip()
        page_count = len(reader.pages)
        if not text:
            raise DocumentError(
                "No readable text was found in this PDF. It may be scanned images."
            )
        return {
            "text": text,
            "count": page_count,
            "count_unit": "page" if page_count == 1 else "pages",
            "pages": page_count,
            "rows": None,
        }

    if kind == "docx":
        try:
            import docx
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise DocumentError("DOCX reading is not available on this server.") from exc
        try:
            document = docx.Document(io.BytesIO(payload))
        except Exception as exc:  # noqa: BLE001
            raise DocumentError("This DOCX file is broken or not a valid DOCX.") from exc
        lines: list[str] = [p.text.strip() for p in document.paragraphs if p.text.strip()]
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    lines.append(" | ".join(cells))
        text = "\n".join(lines).strip()
        if not text:
            raise DocumentError("No readable text was found in this DOCX file.")
        count = len(lines)
        return {
            "text": text,
            "count": count,
            "count_unit": "paragraph" if count == 1 else "paragraphs",
            "pages": None,
            "rows": None,
        }

    try:
        decoded = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentError("This file is not valid UTF-8 text.") from exc

    if kind in {"txt", "md"}:
        if not decoded.strip():
            raise DocumentError("That file has no text in it.")
        count = _count_lines(decoded)
        return {
            "text": decoded.strip(),
            "count": count,
            "count_unit": "line" if count == 1 else "lines",
            "pages": None,
            "rows": None,
        }

    if kind == "csv":
        try:
            rows = list(csv.reader(io.StringIO(decoded)))
        except csv.Error as exc:
            raise DocumentError("This CSV file could not be read.") from exc
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        if not rows:
            raise DocumentError("That CSV file has no rows in it.")
        text = "\n".join(" | ".join(cell.strip() for cell in row) for row in rows)
        return {
            "text": text,
            "count": len(rows),
            "count_unit": "row" if len(rows) == 1 else "rows",
            "pages": None,
            "rows": len(rows),
        }

    if kind == "json":
        if not decoded.strip():
            raise DocumentError("That JSON file is empty.")
        try:
            parsed = json.loads(decoded)
        except json.JSONDecodeError as exc:
            raise DocumentError(
                f"This JSON file is broken: {exc.msg} at line {exc.lineno}."
            ) from exc
        if isinstance(parsed, list):
            count = len(parsed)
            unit = "row" if count == 1 else "rows"
        elif isinstance(parsed, dict):
            count = len(parsed)
            unit = "key" if count == 1 else "keys"
        else:
            count = 1
            unit = "value"
        text = json.dumps(parsed, indent=2, ensure_ascii=False)
        return {
            "text": text,
            "count": count,
            "count_unit": unit,
            "pages": None,
            "rows": count if isinstance(parsed, list) else None,
        }

    raise DocumentError("This file type is not supported in chat.")


def prepare_document(
    data_url: str, name: str, mime: str | None = None
) -> dict[str, Any]:
    """Decode and extract one uploaded document. Never raises DocumentError.

    Returns status='failed' with a plain error for too-big, broken, locked or
    unsupported files so chat can say so instead of pretending it was read.
    """
    clean_name = clean_filename(name)
    result: dict[str, Any] = {
        "name": clean_name,
        "kind": document_kind(clean_name) or "",
        "mime": "",
        "size_bytes": 0,
        "payload": b"",
        "text": "",
        "count": None,
        "count_unit": "",
        "pages": None,
        "rows": None,
        "status": "failed",
        "error": "",
    }
    try:
        payload, data_mime, clean_name = decode_data_url(data_url, name)
    except DocumentError as exc:
        result["name"] = clean_name
        result["error"] = str(exc)
        return result
    result["name"] = clean_name
    result["size_bytes"] = len(payload)
    result["payload"] = payload
    kind = document_kind(clean_name, mime or data_mime)
    if kind is None:
        result["error"] = (
            "Only PDF, DOCX, TXT, MD, CSV and JSON files can be read in chat."
        )
        return result
    result["kind"] = kind
    result["mime"] = DOCUMENT_EXTENSIONS[kind][1]
    try:
        extracted = extract_text(kind, payload)
    except DocumentError as exc:
        result["error"] = str(exc)
        return result
    result.update(extracted)
    result["status"] = "ready"
    result["error"] = ""
    return result


def parse_document(data_url: str, name: str, mime: str | None = None) -> dict[str, Any]:
    """Decode and extract one uploaded document. Raises DocumentError."""
    prepared = prepare_document(data_url, name, mime)
    if prepared["status"] != "ready":
        raise DocumentError(prepared["error"] or "That document could not be read.")
    return prepared


def public_document(doc: dict[str, Any]) -> dict[str, Any]:
    """The chip and metadata shown in chat. Never includes the raw bytes."""
    return {
        "id": doc.get("id"),
        "name": doc.get("name") or "document",
        "kind": doc.get("kind") or "",
        "size_bytes": int(doc.get("size_bytes") or 0),
        "status": doc.get("status") or "ready",
        "error": doc.get("error") or "",
        "count": doc.get("count"),
        "count_unit": doc.get("count_unit") or "",
        "pages": doc.get("pages"),
        "rows": doc.get("rows"),
    }


def document_context(doc: dict[str, Any]) -> str:
    """Text handed to the model: file name, count and extracted text only."""
    size = fmt_size(int(doc.get("size_bytes") or 0))
    count = doc.get("count")
    unit = doc.get("count_unit") or ""
    count_line = f", {count} {unit}" if count is not None else ""
    text = str(doc.get("text") or "")
    truncated = False
    if len(text) > MAX_CONTEXT_CHARS:
        text = text[:MAX_CONTEXT_CHARS]
        truncated = True
    lines = [
        f"Attached document: {doc.get('name')} ({size}, {doc.get('kind')}{count_line})",
        "Extracted text:",
        text,
    ]
    if truncated:
        lines.append(
            f"[Document text was cut after {MAX_CONTEXT_CHARS:,} characters.]"
        )
    return "\n".join(lines)


class ChatDocumentStore:
    """SQLite store for uploaded documents and their extracted text."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def save(
        self,
        *,
        user_id: str,
        conversation_id: str,
        name: str,
        kind: str,
        mime: str,
        size_bytes: int,
        payload: bytes,
        text: str = "",
        count: int | None = None,
        count_unit: str = "",
        pages: int | None = None,
        rows: int | None = None,
        status: str = "ready",
        error: str = "",
        message_id: int | None = None,
    ) -> dict[str, Any]:
        doc_id = uuid4().hex
        timestamp = _now()
        digest = hashlib.sha256(payload).hexdigest() if payload else ""
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO chat_documents (id, user_id, conversation_id, message_id,"
                " name, kind, mime, size_bytes, sha256, payload, extracted_text,"
                " count, count_unit, pages, rows, status, error, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    doc_id,
                    user_id,
                    conversation_id,
                    message_id,
                    name,
                    kind,
                    mime,
                    size_bytes,
                    digest,
                    payload,
                    text,
                    count,
                    count_unit,
                    pages,
                    rows,
                    status,
                    error,
                    timestamp,
                ),
            )
            connection.commit()
        return self.get(doc_id, user_id) or {}

    def attach_message(self, doc_id: str, message_id: int, user_id: str) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE chat_documents SET message_id = ?"
                " WHERE id = ? AND user_id = ?",
                (message_id, doc_id, user_id),
            )
            connection.commit()

    def get(self, doc_id: str, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM chat_documents WHERE id = ? AND user_id = ?",
                (doc_id, user_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "user_id": row["user_id"],
            "conversation_id": row["conversation_id"],
            "message_id": row["message_id"],
            "name": row["name"],
            "kind": row["kind"],
            "mime": row["mime"],
            "size_bytes": row["size_bytes"],
            "sha256": row["sha256"],
            "payload": bytes(row["payload"] or b""),
            "text": row["extracted_text"] or "",
            "count": row["count"],
            "count_unit": row["count_unit"] or "",
            "pages": row["pages"],
            "rows": row["rows"],
            "status": row["status"],
            "error": row["error"] or "",
            "created_at": row["created_at"],
        }

    def for_message(self, message_id: int, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM chat_documents WHERE message_id = ? AND user_id = ?"
                " ORDER BY created_at DESC LIMIT 1",
                (message_id, user_id),
            ).fetchone()
        if row is None:
            return None
        return self.get(row["id"], user_id)
