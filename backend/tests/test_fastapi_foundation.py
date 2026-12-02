"""
ATLAS Enterprise AI — Tests: FastAPI Foundation
Covers OpenAPI generation, health/readiness probes, auth enforcement,
standardised error responses, request tracing, CORS, security headers,
UUID validation, and rate limiting.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import get_supabase_service_client
from app.rate_limit import rate_limiter


@pytest.fixture
def app_client(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-at-least-32-chars-long")
    monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "test-anon-key")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000,https://atlas.example.com/")
    monkeypatch.setenv("RIUS_DISABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_REQUESTS", "5")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")

    get_settings.cache_clear()
    get_supabase_service_client.cache_clear()
    rate_limiter.reset()

    with patch("app.main.ensure_bucket_exists"):
        from app.main import create_app

        app = create_app()
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, app

    get_settings.cache_clear()
    get_supabase_service_client.cache_clear()
    rate_limiter.reset()


class TestOpenAPIAndDocs:
    def test_openapi_schema_lists_all_required_endpoints(self, app_client):
        client, _ = app_client
        res = client.get("/api/openapi.json")
        assert res.status_code == 200
        schema = res.json()
        paths = schema["paths"]

        required_paths = [
            "/health",
            "/api/health/ready",
            "/api/chat",
            "/api/chat/history",
            "/api/chat/conversations",
            "/api/chat/conversations/{conversation_id}",
            "/api/documents/upload",
            "/api/documents",
            "/api/documents/{document_id}",
            "/api/documents/{document_id}/ingest",
            "/api/approvals",
            "/api/approvals/{approval_id}",
            "/api/approvals/{approval_id}/decision",
            "/api/feedback",
            "/api/metrics",
        ]
        for path in required_paths:
            assert path in paths, f"Missing OpenAPI path: {path}"

    def test_docs_and_redoc_accessible(self, app_client):
        client, _ = app_client
        assert client.get("/api/docs").status_code == 200
        assert client.get("/api/redoc").status_code == 200


class TestMiddlewareAndHeaders:
    def test_request_id_generated_and_security_headers_present(self, app_client):
        client, _ = app_client
        res = client.get("/health")
        assert res.status_code == 200
        assert "X-Request-ID" in res.headers
        assert len(res.headers["X-Request-ID"]) > 0
        assert res.headers["X-Content-Type-Options"] == "nosniff"
        assert res.headers["X-Frame-Options"] == "DENY"
        assert res.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    def test_incoming_request_id_propagated(self, app_client):
        client, _ = app_client
        custom_id = "trace-abc-123"
        res = client.get("/health", headers={"X-Request-ID": custom_id})
        assert res.status_code == 200
        assert res.headers["X-Request-ID"] == custom_id

    def test_cors_allows_configured_origins_and_blocks_unknown(self, app_client):
        client, _ = app_client
        allowed = client.options(
            "/health",
            headers={
                "Origin": "https://atlas.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert allowed.headers.get("access-control-allow-origin") == "https://atlas.example.com"

        disallowed = client.options(
            "/health",
            headers={
                "Origin": "https://evil.example.net",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert disallowed.headers.get("access-control-allow-origin") is None


class TestHealthAndReadiness:
    def test_readiness_returns_503_when_db_unavailable(self, app_client):
        client, _ = app_client
        with patch("app.db.get_supabase_service_client", side_effect=RuntimeError("DB down")):
            res = client.get("/api/health/ready")
            assert res.status_code == 503
            body = res.json()
            assert body["code"] == "http_503"
            assert body["error"] == "Database connectivity check failed."
            assert "trace_id" in body


class TestAuthentication:
    @pytest.mark.parametrize(
        "method,url",
        [
            ("GET", "/api/documents"),
            ("GET", "/api/approvals"),
            ("GET", "/api/metrics"),
            ("GET", "/api/chat/conversations"),
            ("POST", "/api/chat"),
        ],
    )
    def test_missing_token_returns_401_with_error_schema(self, app_client, method, url):
        client, _ = app_client
        res = client.request(method, url)
        assert res.status_code == 401
        assert res.headers.get("www-authenticate") == "Bearer"
        body = res.json()
        assert body["code"] == "http_401"
        assert "error" in body
        assert "trace_id" in body

    def test_invalid_token_returns_401(self, app_client):
        client, _ = app_client
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.side_effect = ValueError("Invalid JWT")

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase):
            res = client.get(
                "/api/documents",
                headers={"Authorization": "Bearer bad-token"},
            )
        assert res.status_code == 401
        assert res.json()["code"] == "http_401"

    def test_valid_token_allows_access_and_scopes_to_user(self, app_client):
        client, _ = app_client
        user_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=user_id, email="engineer@atlas.ai")
        )
        mock_table = mock_supabase.table.return_value
        mock_table.select.return_value.eq.return_value.order.return_value.execute.return_value = SimpleNamespace(
            data=[]
        )

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.documents.get_supabase_service_client", return_value=mock_supabase):
            res = client.get(
                "/api/documents",
                headers={"Authorization": "Bearer valid-token"},
            )

        assert res.status_code == 200
        assert res.json() == {"documents": [], "total": 0}
        mock_table.select.return_value.eq.assert_called_with("user_id", user_id)


class TestErrorHandlingAndValidation:
    def test_invalid_uuid_path_returns_422_validation_error(self, app_client):
        client, _ = app_client
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=str(uuid.uuid4()), email="u@atlas.ai")
        )

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase):
            res = client.get(
                "/api/documents/not-a-uuid",
                headers={"Authorization": "Bearer valid-token"},
            )
        assert res.status_code == 422
        body = res.json()
        assert body["code"] == "validation_error"
        assert body["error"] == "Request validation failed."

    def test_missing_document_returns_404(self, app_client):
        client, _ = app_client
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=str(uuid.uuid4()), email="u@atlas.ai")
        )
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(data=None)

        doc_id = str(uuid.uuid4())
        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.documents.get_supabase_service_client", return_value=mock_supabase):
            res = client.get(
                f"/api/documents/{doc_id}",
                headers={"Authorization": "Bearer valid-token"},
            )
        assert res.status_code == 404
        assert res.json()["code"] == "http_404"

    def test_unhandled_exception_does_not_leak_internals(self, app_client):
        client, app = app_client

        @app.get("/_test_boom")
        async def boom():
            raise RuntimeError("SECRET_DB_PASSWORD_LEAK")

        res = client.get("/_test_boom")
        assert res.status_code == 500
        body = res.json()
        assert body["code"] == "internal_server_error"
        assert "SECRET_DB_PASSWORD_LEAK" not in res.text
        assert body["detail"] is None


class TestRateLimiting:
    def test_chat_endpoint_rate_limit_enforced(self, app_client):
        client, _ = app_client
        user_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=user_id, email="u@atlas.ai")
        )

        mock_graph = MagicMock()

        async def fake_ainvoke(state):
            return {"final_answer": "ok", "sources": [], "rag_result": {"retrieved_count": 0}}

        mock_graph.ainvoke = fake_ainvoke

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.services.chat_service.get_compiled_graph", return_value=mock_graph):
            for _ in range(5):
                r = client.post(
                    "/api/chat",
                    json={"question": "hi"},
                    headers={"Authorization": "Bearer token-1"},
                )
                assert r.status_code == 200

            # 6th request within window triggers 429
            blocked = client.post(
                "/api/chat",
                json={"question": "hi"},
                headers={"Authorization": "Bearer token-1"},
            )
            assert blocked.status_code == 429
            assert "Retry-After" in blocked.headers
            assert blocked.json()["code"] == "http_429"
