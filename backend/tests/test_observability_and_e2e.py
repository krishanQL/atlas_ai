"""
ATLAS Enterprise AI — Tests: Observability, Telemetry & Full API E2E
Covers provider-independent tracing, GlassFlow RIUS optional fallback and
forwarding, TelemetryCollector latency/error-rate calculations, PDF page
extraction, /api/metrics aggregation, and full chat/feedback/history E2E.
"""

from __future__ import annotations

import io
import sys
import types
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import get_supabase_service_client
from app.observability import (
    CompositeTracer,
    StructlogTracer,
    TracerProtocol,
    get_tracer,
    reset_tracer,
    telemetry_collector,
)
from app.rate_limit import rate_limiter
from app.services.document_processor import extract_pdf_pages

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)


class TestObservabilityAbstraction:
    def test_structlog_tracer_implements_protocol_and_works_when_rius_disabled(self, monkeypatch):
        monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-at-least-32-chars-long")
        monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "test-anon-key")
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
        monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
        monkeypatch.setenv("RIUS_DISABLED", "true")

        get_settings.cache_clear()
        reset_tracer()

        tr = get_tracer()
        assert isinstance(tr, StructlogTracer)
        assert isinstance(tr, TracerProtocol)
        with tr.trace("unit.test.span", component="observability") as span:
            span.set_attribute("ok", True)
        tr.record_event("unit.test.event", count=1)

        get_settings.cache_clear()
        reset_tracer()

    def test_rius_enabled_but_missing_sdk_falls_back_gracefully(self, monkeypatch):
        monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-at-least-32-chars-long")
        monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "test-anon-key")
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
        monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
        monkeypatch.setenv("RIUS_DISABLED", "false")
        monkeypatch.setenv("RIUS_API_KEY", "rius-test-key")

        get_settings.cache_clear()
        reset_tracer()

        tr = get_tracer()
        # App continues functioning with StructlogTracer fallback
        assert isinstance(tr, StructlogTracer)
        with tr.trace("fallback.span"):
            pass

        get_settings.cache_clear()
        reset_tracer()

    def test_rius_enabled_with_sdk_forwards_spans_and_events(self, monkeypatch):
        monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-at-least-32-chars-long")
        monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "test-anon-key")
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
        monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
        monkeypatch.setenv("RIUS_DISABLED", "false")
        monkeypatch.setenv("RIUS_API_KEY", "rius-test-key")

        fake_external = MagicMock()
        fake_span = MagicMock()
        fake_external.trace.return_value = fake_span

        fake_module = types.ModuleType("glassflow_rius")
        fake_module.Tracer = MagicMock(return_value=fake_external)  # type: ignore[attr-defined]

        get_settings.cache_clear()
        reset_tracer()

        with patch.dict(sys.modules, {"glassflow_rius": fake_module}):
            tr = get_tracer()
            assert isinstance(tr, CompositeTracer)
            with tr.trace("rius.span", user_id="u1") as span:
                span.set_attribute("chunks", 3)
            tr.record_event("rius.event", status="ok")

        fake_external.trace.assert_called_once_with("rius.span", user_id="u1")
        fake_span.set_attribute.assert_called_once_with("chunks", 3)
        fake_external.record_event.assert_called_once_with("rius.event", status="ok")

        get_settings.cache_clear()
        reset_tracer()


class TestTelemetryAndMetrics:
    def test_telemetry_collector_computes_latency_and_error_rate(self):
        telemetry_collector.reset()
        uid = str(uuid.uuid4())

        empty = telemetry_collector.snapshot(uid)
        assert empty["average_latency_ms"] is None
        assert empty["error_rate"] is None

        telemetry_collector.record_request(uid, latency_ms=100.0, success=True)
        telemetry_collector.record_request(uid, latency_ms=200.0, success=False)
        snap = telemetry_collector.snapshot(uid)
        assert snap["total_requests"] == 2
        assert snap["error_count"] == 1
        assert snap["average_latency_ms"] == 150.0
        assert snap["error_rate"] == 0.5
        telemetry_collector.reset()


class TestPDFExtractionUnit:
    def test_extract_pdf_pages_handles_valid_pdf(self):
        # Minimal valid 1-page PDF with text object
        minimal_pdf = (
            b"%PDF-1.4\n"
            b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
            b"4 0 obj << /Length 44 >> stream\n"
            b"BT /F1 12 Tf 10 100 Td (ATLAS PDF Test) Tj ET\n"
            b"endstream endobj\n"
            b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
            b"xref\n0 6\n"
            b"0000000000 65535 f \n"
            b"0000000009 00000 n \n"
            b"0000000058 00000 n \n"
            b"0000000115 00000 n \n"
            b"0000000241 00000 n \n"
            b"0000000335 00000 n \n"
            b"trailer << /Size 6 /Root 1 0 R >>\n"
            b"startxref\n405\n%%EOF\n"
        )
        pages = extract_pdf_pages(minimal_pdf)
        assert len(pages) == 1
        assert pages[0]["page"] == 1
        assert "ATLAS PDF Test" in pages[0]["text"]


class TestEndToEndAPIFlow:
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
        telemetry_collector.reset()
        reset_tracer()

        with patch("app.main.ensure_bucket_exists"):
            from app.main import create_app

            app = create_app()
            with TestClient(app, raise_server_exceptions=False) as client:
                yield client

        get_settings.cache_clear()
        get_supabase_service_client.cache_clear()
        rate_limiter.reset()
        telemetry_collector.reset()
        reset_tracer()

    def test_chat_metrics_and_feedback_api_flow(self, api_client):
        user_id = str(uuid.uuid4())
        conv_id = str(uuid.uuid4())
        msg_id = str(uuid.uuid4())
        headers = {"Authorization": "Bearer valid-e2e-token"}

        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=user_id, email="e2e@atlas.ai")
        )

        # Mock graph response for POST /api/chat
        mock_graph = MagicMock()

        async def fake_ainvoke(state):
            return {
                "assistant_message_id": msg_id,
                "final_answer": "Policy SEC-402 applies [Source 1].",
                "sources": [
                    {
                        "index": 1,
                        "document_id": str(uuid.uuid4()),
                        "chunk_index": 0,
                        "page": 2,
                        "similarity": 0.91,
                        "file_name": "sec.pdf",
                        "excerpt": "Policy SEC-402...",
                    }
                ],
                "grounded": True,
                "requires_approval": False,
                "rag_result": {"retrieved_count": 1, "grounded": True},
            }

        mock_graph.ainvoke = fake_ainvoke

        # Mock table queries for /api/feedback and /api/metrics
        mock_table = mock_supabase.table.return_value
        mock_table.insert.return_value.execute.return_value = SimpleNamespace(data=[{"id": str(uuid.uuid4())}])
        mock_table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(
            data=[
                {
                    "role": "assistant",
                    "conversation_id": conv_id,
                    "sources": [{"index": 1}],
                    "metadata": {"usage": {"total_tokens": 120}, "latency_ms": 420.5},
                }
            ],
            count=1,
        )
        (
            mock_table.select.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value
        ) = SimpleNamespace(data=[])

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.services.chat_service.get_compiled_graph", return_value=mock_graph), \
             patch("app.routes.feedback.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.metrics.get_supabase_service_client", return_value=mock_supabase):
            chat_res = api_client.post(
                "/api/chat",
                json={"question": "What policy applies?", "conversation_id": conv_id},
                headers=headers,
            )
            assert chat_res.status_code == 200
            body = chat_res.json()
            assert body["message_id"] == msg_id
            assert body["grounded"] is True

            fb_res = api_client.post(
                "/api/feedback",
                json={"message_id": msg_id, "rating": "up", "comment": "Accurate"},
                headers=headers,
            )
            assert fb_res.status_code == 201

            metrics_res = api_client.get("/api/metrics", headers=headers)
            assert metrics_res.status_code == 200
            m = metrics_res.json()
            assert m["usage"]["total_tokens"] == 120
            assert m["usage"]["average_latency_ms"] == 420.5
            assert m["usage"]["error_rate"] == 0.0

    @pytest.mark.asyncio
    async def test_graph_handles_gemini_rate_limit_cleanly(self):
        from app.graph import node_generate_response
        from app.services.retrieval import RetrievedChunk

        state = {
            "validated_question": "What is the policy?",
            "retrieved_chunks": [
                RetrievedChunk(
                    chunk_id="c1",
                    document_id=str(uuid.uuid4()),
                    file_name="p.pdf",
                    chunk_index=0,
                    page=1,
                    content="Policy text",
                    similarity=0.9,
                )
            ],
            "sources": [{"index": 1}],
            "history": [],
            "requires_approval": False,
        }
        with patch(
            "app.graph.generate_response_with_metadata",
            AsyncMock(side_effect=RuntimeError("429 RESOURCE_EXHAUSTED")),
        ):
            out = await node_generate_response(state)  # type: ignore[arg-type]

        assert "rate limit exceeded" in out["error"].lower()
