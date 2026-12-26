"""Chat documents: real extraction for six types, honest failures and history."""

from __future__ import annotations

import base64
import io
import json

import docx
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.chat import get_gateway, get_memory_store, get_store
from app.main import app
from app.services.chat_documents import (
    ChatDocumentStore,
    DocumentError,
    MAX_DOCUMENT_BYTES,
    prepare_document,
)
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelReply


class StubGateway:
    def __init__(self, reply: ModelReply | None = None) -> None:
        self.reply_value = reply or ModelReply(text="I read it.", source="model")
        self.calls: list[list[dict]] = []

    def reply(self, history, *, context=None, image=None):
        self.calls.append([dict(item) for item in history])
        return self.reply_value


def data_url(payload: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(payload).decode()}"


def make_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = [0]
    for index, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets[1:]:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return out


def make_docx() -> bytes:
    document = docx.Document()
    document.add_paragraph("Harbor Coffee notes")
    document.add_paragraph("Roast on Friday.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_each_supported_type_extracts_real_text_and_count() -> None:
    pdf = prepare_document(data_url(make_pdf("Harbor Coffee PDF"), "application/pdf"), "menu.pdf")
    assert pdf["status"] == "ready"
    assert "Harbor Coffee PDF" in pdf["text"]
    assert pdf["pages"] == 1 and pdf["count_unit"] == "page"

    doc = prepare_document(
        data_url(make_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        "notes.docx",
    )
    assert doc["status"] == "ready"
    assert "Harbor Coffee notes" in doc["text"]
    assert doc["count"] == 2
    assert doc["count_unit"] == "paragraphs"

    txt = prepare_document(data_url(b"line one\nline two\n", "text/plain"), "notes.txt")
    assert txt["status"] == "ready" and txt["count"] == 2 and txt["count_unit"] == "lines"

    md = prepare_document(data_url(b"# Title\n\nBody text.\n", "text/markdown"), "readme.md")
    assert md["status"] == "ready" and "Body text." in md["text"]

    csv_doc = prepare_document(
        data_url(b"name,price\ncoffee,4\ncake,6\n", "text/csv"), "menu.csv"
    )
    assert csv_doc["status"] == "ready" and csv_doc["rows"] == 3
    assert csv_doc["count_unit"] == "rows"
    assert "coffee | 4" in csv_doc["text"]

    json_doc = prepare_document(
        data_url(json.dumps([{"a": 1}, {"a": 2}]).encode(), "application/json"), "data.json"
    )
    assert json_doc["status"] == "ready" and json_doc["rows"] == 2
    assert '"a": 2' in json_doc["text"]


def test_broken_files_fail_with_plain_reasons() -> None:
    broken_pdf = prepare_document(data_url(b"%PDF-1.4 not really", "application/pdf"), "bad.pdf")
    assert broken_pdf["status"] == "failed"
    assert "PDF" in broken_pdf["error"]

    broken_docx = prepare_document(
        data_url(b"not a zip file", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        "bad.docx",
    )
    assert broken_docx["status"] == "failed"
    assert "DOCX" in broken_docx["error"]

    broken_json = prepare_document(
        data_url(b'{"a": }', "application/json"), "bad.json"
    )
    assert broken_json["status"] == "failed"
    assert "broken" in broken_json["error"]

    broken_text = prepare_document(data_url(b"\xff\xfe\x00bad", "text/plain"), "bad.txt")
    assert broken_text["status"] == "failed"
    assert "UTF-8" in broken_text["error"]

    unsupported = prepare_document(data_url(b"hello", "application/zip"), "file.zip")
    assert unsupported["status"] == "failed"
    assert "PDF, DOCX" in unsupported["error"]


def test_too_big_file_fails_without_reading() -> None:
    huge = b"a" * (MAX_DOCUMENT_BYTES + 1)
    result = prepare_document(data_url(huge, "text/plain"), "huge.txt")
    assert result["status"] == "failed"
    assert "larger than 5 MB" in result["error"]


def test_parse_document_raises_document_error_for_unsupported() -> None:
    from app.services.chat_documents import parse_document

    with pytest.raises(DocumentError):
        parse_document(data_url(b"hello", "application/zip"), "file.zip")


def use_store(tmp_path) -> ChatStore:
    store = ChatStore(tmp_path / "chat-docs.db")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(
        tmp_path / "chat-docs-memory.db"
    )
    return store


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_document_reaches_model_as_text_and_is_kept_as_a_chip(tmp_path) -> None:
    store = use_store(tmp_path)
    gateway = StubGateway()
    app.dependency_overrides[get_gateway] = lambda: gateway
    payload = b"name,price\ncoffee,4\ncake,6\n"
    url = data_url(payload, "text/csv")

    async with make_client() as client:
        response = await client.post(
            "/api/chat",
            json={
                "message": "What does this cost?",
                "document": url,
                "document_name": "menu.csv",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["source"] == "model"
        assert body["document"]["name"] == "menu.csv"
        assert body["document"]["size_bytes"] == len(payload)
        assert body["document"]["rows"] == 3
        assert body["document"]["status"] == "ready"
        # The raw file is never sent to the model.
        assert all("base64" not in item["content"] and "data:" not in item["content"] for item in gateway.calls[-1])
        seen = gateway.calls[-1][-1]["content"]
        assert "menu.csv" in seen
        assert "3 rows" in seen
        assert "coffee | 4" in seen

        conversation = (
            await client.get(f"/api/conversations/{body['conversation_id']}")
        ).json()
        user_message = conversation["messages"][0]
        assert "[document attached]" in user_message["content"]
        assert user_message["document"]["name"] == "menu.csv"
        assert user_message["document"]["status"] == "ready"

    kept = ChatDocumentStore(tmp_path / "chat-docs.db").for_message(
        user_message["id"], "local-owner"
    )
    assert kept is not None
    assert kept["payload"] == payload
    assert "coffee" in kept["text"]

    # A later turn still gives the assistant the extracted text, not the raw file.
    async with make_client() as client:
        await client.post(
            "/api/chat",
            json={
                "message": "And what was in the file?",
                "conversation_id": body["conversation_id"],
            },
        )
    later_history = gateway.calls[-1]
    earlier = [item for item in later_history if item["role"] == "user"][0]["content"]
    assert "menu.csv" in earlier
    assert "coffee | 4" in earlier


@pytest.mark.anyio
async def test_document_alone_uses_a_default_question(tmp_path) -> None:
    use_store(tmp_path)
    gateway = StubGateway()
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with make_client() as client:
        response = await client.post(
            "/api/chat",
            json={
                "document": data_url(b"hello pdf-less text", "text/plain"),
                "document_name": "note.txt",
            },
        )
    assert response.status_code == 200
    assert gateway.calls
    stored = ChatStore(tmp_path / "chat-docs.db").get_conversation(
        response.json()["conversation_id"]
    )
    assert stored["messages"][0]["content"].startswith("Read this file")


@pytest.mark.anyio
async def test_broken_file_says_so_and_never_calls_the_model(tmp_path) -> None:
    store = use_store(tmp_path)
    gateway = StubGateway()
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with make_client() as client:
        response = await client.post(
            "/api/chat",
            json={
                "message": "Read this",
                "document": data_url(b'{"a": }', "application/json"),
                "document_name": "broken.json",
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert gateway.calls == []
    assert body["source"] == "local"
    assert "could not read broken.json" in body["reply"]
    assert "not read" in body["reply"]
    assert body["document"]["status"] == "failed"
    assert "broken" in body["document"]["error"]
    stored = store.get_conversation(body["conversation_id"])
    assert stored["messages"][0]["content"].endswith("[document attached]")


@pytest.mark.anyio
async def test_oversized_document_is_refused_honestly(tmp_path) -> None:
    use_store(tmp_path)
    gateway = StubGateway()
    app.dependency_overrides[get_gateway] = lambda: gateway
    huge = base64.b64encode(b"a" * (MAX_DOCUMENT_BYTES + 1)).decode()
    url = "data:text/plain;base64," + huge

    async with make_client() as client:
        response = await client.post(
            "/api/chat",
            json={"document": url, "document_name": "huge.txt"},
        )
    assert response.status_code == 200
    body = response.json()
    assert gateway.calls == []
    assert "larger than 5 MB" in body["reply"]
    assert body["document"]["status"] == "failed"
