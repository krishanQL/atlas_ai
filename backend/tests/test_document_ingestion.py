"""
ATLAS Enterprise AI — Tests: Document Ingestion Pipeline
Covers file content validation, extraction (PDF/DOCX/TXT), chunking with
page metadata, bounded upload size, duplicate prevention, idempotent retry,
failure status handling, and live end-to-end ingestion.
"""

from __future__ import annotations

import io
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from docx import Document as DocxDocument
from dotenv import load_dotenv
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import get_supabase_service_client
from app.guardrails import GuardrailError, validate_file_content
from app.rate_limit import rate_limiter
from app.services.document_processor import (
    build_chunk_payloads,
    extract_text_from_docx,
    ingest_document,
    normalize_text,
)
from app.storage import delete_document as storage_delete
from app.storage import upload_document
from app.vector import _get_conn, delete_document_chunks, similarity_search

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)


def _make_docx_bytes(paragraph_text: str, table_cell: str | None = None) -> bytes:
    doc = DocxDocument()
    doc.add_paragraph(paragraph_text)
    if table_cell:
        table = doc.add_table(rows=1, cols=1)
        table.cell(0, 0).text = table_cell
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class TestFileContentValidation:
    def test_valid_pdf_header_passes(self):
        validate_file_content("policy.pdf", "application/pdf", b"%PDF-1.4\n...")

    def test_disguised_pdf_fails(self):
        with pytest.raises(GuardrailError) as exc:
            validate_file_content("fake.pdf", "application/pdf", b"Not a PDF")
        assert exc.value.code == "invalid_pdf_content"

    def test_valid_docx_archive_passes(self):
        raw = _make_docx_bytes("Enterprise policy text")
        validate_file_content(
            "policy.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            raw,
        )

    def test_corrupt_docx_fails(self):
        with pytest.raises(GuardrailError) as exc:
            validate_file_content(
                "corrupt.docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                b"PK\x03\x04corrupted",
            )
        assert exc.value.code == "corrupt_docx"

    def test_disguised_executable_as_txt_fails(self):
        with pytest.raises(GuardrailError) as exc:
            validate_file_content("malware.txt", "text/plain", b"MZ\x90\x00\x03")
        assert exc.value.code == "disguised_file_content"

    def test_binary_nul_bytes_in_txt_fails(self):
        with pytest.raises(GuardrailError) as exc:
            validate_file_content("binary.txt", "text/plain", b"abc\x00def")
        assert exc.value.code == "binary_in_text_file"

    def test_empty_file_fails(self):
        with pytest.raises(GuardrailError) as exc:
            validate_file_content("empty.txt", "text/plain", b"")
        assert exc.value.code == "empty_file"


class TestExtractionAndMetadata:
    def test_docx_extracts_paragraphs_and_tables(self):
        raw = _make_docx_bytes("Paragraph content", table_cell="Table cell value")
        text = extract_text_from_docx(raw)
        assert "Paragraph content" in text
        assert "Table cell value" in text

    def test_normalize_text_strips_control_chars(self):
        raw = "Hello\x00\x07   ATLAS\n\n\tEnterprise"
        assert normalize_text(raw) == "Hello ATLAS Enterprise"

    def test_build_chunk_payloads_preserves_pdf_pages(self):
        sections = [
            {"page": 1, "text": "First page content about security."},
            {"page": 2, "text": "Second page content about compliance."},
        ]
        payloads = build_chunk_payloads(
            sections=sections,
            file_name="handbook.pdf",
            document_id="doc-123",
            chunk_size=100,
            overlap=10,
        )
        assert len(payloads) == 2
        assert payloads[0]["chunk_index"] == 0
        assert payloads[0]["metadata"]["page"] == 1
        assert payloads[1]["chunk_index"] == 1
        assert payloads[1]["metadata"]["page"] == 2
        assert payloads[1]["metadata"]["file_name"] == "handbook.pdf"


class TestUploadAndIngestionUnit:
    @pytest.fixture
    def api_client(self, monkeypatch):
        monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-at-least-32-chars-long")
        monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "test-anon-key")
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
        monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
        monkeypatch.setenv("RIUS_DISABLED", "true")

        get_settings.cache_clear()
        get_supabase_service_client.cache_clear()
        rate_limiter.reset()

        with patch("app.main.ensure_bucket_exists"):
            from app.main import create_app

            app = create_app()
            with TestClient(app, raise_server_exceptions=False) as client:
                yield client

        get_settings.cache_clear()
        get_supabase_service_client.cache_clear()
        rate_limiter.reset()

    def test_duplicate_upload_returns_409(self, api_client):
        user_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=user_id, email="user@atlas.ai")
        )
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.neq.return_value.limit.return_value.execute.return_value
        ) = SimpleNamespace(
            data=[{"id": str(uuid.uuid4()), "status": "indexed", "file_name": "policy.txt"}]
        )

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.documents.get_supabase_service_client", return_value=mock_supabase):
            res = api_client.post(
                "/api/documents/upload",
                files={"file": ("policy.txt", b"Duplicate document content", "text/plain")},
                headers={"Authorization": "Bearer valid-token"},
            )

        assert res.status_code == 409
        assert "already exists" in res.json()["error"]

    def test_retry_on_processing_returns_409(self, api_client):
        user_id = str(uuid.uuid4())
        doc_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=user_id, email="user@atlas.ai")
        )
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(data={"id": doc_id, "status": "processing"})

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.documents.get_supabase_service_client", return_value=mock_supabase):
            res = api_client.post(
                f"/api/documents/{doc_id}/ingest",
                headers={"Authorization": "Bearer valid-token"},
            )

        assert res.status_code == 409

    def test_retry_on_failed_queues_ingestion(self, api_client):
        user_id = str(uuid.uuid4())
        doc_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=user_id, email="user@atlas.ai")
        )
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(data={"id": doc_id, "status": "failed"})

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.documents.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.documents.enqueue_ingestion") as mock_enqueue:
            res = api_client.post(
                f"/api/documents/{doc_id}/ingest",
                headers={"Authorization": "Bearer valid-token"},
            )

        assert res.status_code == 202
        mock_enqueue.assert_called_once()

    @pytest.mark.asyncio
    async def test_ingest_document_failure_marks_failed_not_indexed(self):
        doc_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(
            data={
                "id": doc_id,
                "user_id": user_id,
                "file_name": "empty.txt",
                "storage_path": f"{user_id}/empty.txt",
                "file_type": "text/plain",
            }
        )

        with patch("app.services.document_processor.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.services.document_processor.download_document", return_value=b"   \n  "):
            await ingest_document(doc_id, user_id)

        update_calls = mock_supabase.table.return_value.update.call_args_list
        assert any(call.args[0].get("status") == "failed" for call in update_calls)
        assert not any(call.args[0].get("status") == "indexed" for call in update_calls)

    @pytest.mark.asyncio
    async def test_ingest_document_is_idempotent_on_retry(self):
        doc_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(
            data={
                "id": doc_id,
                "user_id": user_id,
                "file_name": "notes.txt",
                "storage_path": f"{user_id}/notes.txt",
                "file_type": "text/plain",
            }
        )

        with patch("app.services.document_processor.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.services.document_processor.download_document", return_value=b"ATLAS Enterprise AI test content."), \
             patch("app.services.document_processor.embed_texts", AsyncMock(return_value=[[0.1] * 768])), \
             patch("app.services.document_processor.delete_document_chunks", AsyncMock(return_value=1)) as mock_del, \
             patch("app.services.document_processor.store_chunks", AsyncMock(return_value=1)) as mock_store:
            await ingest_document(doc_id, user_id)

        mock_del.assert_awaited_once_with(doc_id, user_id)
        mock_store.assert_awaited_once()
        update_calls = mock_supabase.table.return_value.update.call_args_list
        assert any(call.args[0].get("status") == "indexed" and call.args[0].get("total_chunks") == 1 for call in update_calls)


# ------------------------------------------------------------------ #
# Live End-to-End Integration Test (Supabase Storage + DB + Gemini)
# ------------------------------------------------------------------ #
@pytest.mark.live
@pytest.mark.asyncio
async def test_live_end_to_end_document_ingestion():
    """
    Upload DOCX to live Supabase Storage -> run live ingestion with Gemini embeddings
    -> store in live pgvector -> verify idempotency on retry -> verify vector search -> clean up.
    """
    get_settings.cache_clear()
    get_supabase_service_client.cache_clear()

    client = get_supabase_service_client()
    conn = await _get_conn()
    doc_id = str(uuid.uuid4())
    storage_path = ""
    user_id = None

    try:
        user_row = await conn.fetchrow("SELECT id FROM auth.users LIMIT 1;")
        if user_row:
            user_id = str(user_row["id"])
        else:
            created = client.auth.admin.create_user(
                {
                    "email": f"ingest_{uuid.uuid4().hex[:8]}@example.com",
                    "password": "TestPassword123!",
                    "email_confirm": True,
                }
            )
            user_id = created.user.id

        docx_bytes = _make_docx_bytes(
            "ATLAS Enterprise AI requires human approval for production database migrations.",
            table_cell="Policy Code: SEC-402 | Owner: Platform Engineering",
        )
        storage_path = f"{user_id}/e2e_{doc_id}.docx"
        docx_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

        upload_document(storage_path, docx_bytes, docx_mime)

        client.table("documents").insert(
            {
                "id": doc_id,
                "user_id": user_id,
                "file_name": "security_policy.docx",
                "storage_path": storage_path,
                "file_type": docx_mime,
                "file_size": len(docx_bytes),
                "content_hash": "e2e_test_hash_" + doc_id,
                "status": "uploaded",
                "total_chunks": 0,
            }
        ).execute()

        # Run ingestion twice to verify idempotency
        await ingest_document(doc_id, user_id)
        await ingest_document(doc_id, user_id)

        doc_row = (
            client.table("documents")
            .select("*")
            .eq("id", doc_id)
            .eq("user_id", user_id)
            .single()
            .execute()
        ).data
        assert doc_row["status"] == "indexed"
        assert doc_row["total_chunks"] == 1

        # Verify pgvector contains exactly 1 chunk (not 2)
        chunk_rows = await conn.fetch(
            "SELECT id, content, metadata FROM document_chunks WHERE document_id = $1;",
            doc_id,
        )
        assert len(chunk_rows) == 1
        assert "SEC-402" in chunk_rows[0]["content"]

        # Verify retrieval via live Gemini query embedding
        from app.embeddings import embed_query

        q_vec = await embed_query("What policy code requires human approval for database migrations?")
        hits = await similarity_search(
            query_embedding=q_vec,
            user_id=user_id,
            document_ids=[doc_id],
            top_k=3,
            threshold=0.4,
        )
        assert len(hits) == 1
        assert str(hits[0]["document_id"]) == doc_id

    finally:
        if user_id:
            await delete_document_chunks(doc_id, user_id)
            client.table("documents").delete().eq("id", doc_id).execute()
        if storage_path:
            try:
                storage_delete(storage_path)
            except Exception:
                pass
        await conn.close()
