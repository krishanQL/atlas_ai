"""
ATLAS Enterprise AI — Supabase Database & Storage Integration Tests
Validates real database tables, pgvector vector insertion, RLS, and Storage bucket.
"""

import os
import uuid
from pathlib import Path
from dotenv import load_dotenv
import pytest

# Ensure real .env is loaded and settings cache is fresh
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)
from app.config import get_settings
from app.db import get_supabase_service_client
get_settings.cache_clear()
get_supabase_service_client.cache_clear()

from app.storage import upload_document, download_document, delete_document, BUCKET_NAME
from app.vector import _get_conn, store_chunks, similarity_search, delete_document_chunks


pytestmark = [pytest.mark.asyncio, pytest.mark.live]


@pytest.mark.asyncio
async def test_supabase_db_tables_exist():
    """Verify all 7 required tables exist in PostgreSQL."""
    conn = await _get_conn()
    try:
        tables = await conn.fetch(
            """
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public';
            """
        )
        table_names = {r["table_name"] for r in tables}
        expected = {
            "profiles",
            "documents",
            "document_chunks",
            "chat_messages",
            "approvals",
            "feedback",
            "audit_events",
        }
        assert expected.issubset(table_names), f"Missing tables: {expected - table_names}"
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_pgvector_extension_and_dimension():
    """Verify vector extension and vector(768) dimension on document_chunks."""
    conn = await _get_conn()
    try:
        ext = await conn.fetchrow("SELECT extname FROM pg_extension WHERE extname = 'vector';")
        assert ext is not None, "pgvector extension is not installed"

        col = await conn.fetchrow(
            """
            SELECT atttypmod 
            FROM pg_attribute 
            WHERE attrelid = 'public.document_chunks'::regclass 
              AND attname = 'embedding';
            """
        )
        assert col is not None and col["atttypmod"] == 768, f"Expected dimension 768, got {col}"
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_vector_storage_and_similarity_search():
    """Verify storing vector chunks and performing cosine similarity search."""
    conn = await _get_conn()
    client = get_supabase_service_client()
    
    # Check if there is an existing user in auth.users, or create a temporary test user
    test_user_id = None
    existing_user_row = await conn.fetchrow("SELECT id FROM auth.users LIMIT 1;")
    if existing_user_row:
        test_user_id = str(existing_user_row["id"])
    else:
        # Create a test user via service role
        test_email = f"test_{uuid.uuid4().hex[:8]}@example.com"
        created = client.auth.admin.create_user({"email": test_email, "password": "TestPassword123!", "email_confirm": True})
        test_user_id = created.user.id

    test_doc_id = str(uuid.uuid4())

    try:
        # Create a dummy indexed document record first to satisfy foreign key and retrieval filter
        await conn.execute(
            """
            INSERT INTO documents (id, user_id, file_name, storage_path, file_type, file_size, status)
            VALUES ($1, $2, 'test.pdf', 'test/test.pdf', 'application/pdf', 1024, 'indexed');
            """,
            test_doc_id,
            test_user_id,
        )

        # Generate a test 768-dimensional embedding
        sample_vector = [0.05] * 768
        chunks = [
            {
                "chunk_index": 0,
                "content": "ATLAS Enterprise AI integration test chunk content",
                "embedding": sample_vector,
                "metadata": {"file_name": "test.pdf", "page": 1},
            }
        ]

        stored_count = await store_chunks(test_doc_id, test_user_id, chunks)
        assert stored_count == 1

        # Search with the same vector - cosine similarity should be close to 1.0
        results = await similarity_search(
            query_embedding=sample_vector,
            user_id=test_user_id,
            top_k=5,
            threshold=0.5,
        )
        assert len(results) >= 1
        assert str(results[0]["document_id"]) == test_doc_id
        assert results[0]["similarity"] > 0.99

        # Search with a different user_id - isolation should yield 0 results
        other_user_id = str(uuid.uuid4())
        isolated_results = await similarity_search(
            query_embedding=sample_vector,
            user_id=other_user_id,
            top_k=5,
            threshold=0.5,
        )
        assert len(isolated_results) == 0

        # Clean up chunks
        deleted = await delete_document_chunks(test_doc_id, test_user_id)
        assert deleted == 1

    finally:
        # Clean up dummy document
        await conn.execute("DELETE FROM documents WHERE id = $1;", test_doc_id)
        await conn.close()


@pytest.mark.asyncio
async def test_api_readiness_probe():
    """Verify FastAPI readiness probe against live database."""
    from fastapi.testclient import TestClient
    from app.main import create_app
    app = create_app()
    with TestClient(app) as client:
        res = client.get("/api/health/ready")
        assert res.status_code == 200
        assert res.json() == {"status": "ready", "database": "connected"}


async def test_supabase_storage_roundtrip():
    """Verify file upload, download, and delete against atlas-documents bucket."""
    test_user_id = str(uuid.uuid4())
    storage_path = f"{test_user_id}/integration_test.txt"
    payload = b"Storage integration test payload for ATLAS Enterprise AI"

    # Upload
    uploaded_path = upload_document(storage_path, payload, "text/plain")
    assert uploaded_path == storage_path

    # Download
    downloaded = download_document(storage_path)
    assert downloaded == payload

    # Delete
    delete_document(storage_path)
