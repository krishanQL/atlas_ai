"""
ATLAS Enterprise AI — Tests: Health endpoints
"""

import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-at-least-32-chars-long")
    monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "test-anon-key")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("RIUS_DISABLED", "true")

    from app.config import get_settings
    from app.db import get_supabase_service_client
    get_settings.cache_clear()
    get_supabase_service_client.cache_clear()

    with patch("app.main.ensure_bucket_exists"):
        from app.main import create_app
        test_app = create_app()
        with TestClient(test_app, raise_server_exceptions=False) as c:
            yield c
    from app.db import get_supabase_service_client
    get_settings.cache_clear()
    get_supabase_service_client.cache_clear()


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


def test_health_has_version(client):
    response = client.get("/health")
    data = response.json()
    assert "version" in data
    assert "app" in data
