"""
ATLAS Enterprise AI — Tests: Vector Retrieval & RAG Pipeline
Covers retrieval filtering/deduplication, citation validation,
no-context honesty fallback, document scoping, cross-user isolation,
and live end-to-end RAG with Gemini + Supabase pgvector.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from dotenv import load_dotenv

from app.config import get_settings
from app.db import get_supabase_service_client
from app.embeddings import embed_texts, get_embedding_provider
from app.guardrails import GuardrailError
from app.llm import LLMResult, TokenUsage, get_llm_provider
from app.rag import NO_CONTEXT_MESSAGE, rag_answer, validate_citations
from app.services.retrieval import RetrievedChunk, retrieve_relevant_chunks
from app.vector import _get_conn, delete_document_chunks, store_chunks

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)


class TestRetrievalUnit:
    @pytest.mark.asyncio
    async def test_empty_query_raises_guardrail_error(self):
        with pytest.raises(GuardrailError) as exc:
            await retrieve_relevant_chunks("   ", user_id=str(uuid.uuid4()))
        assert exc.value.code == "empty_input"

    @pytest.mark.asyncio
    async def test_deduplicates_and_parses_page_metadata(self):
        doc_id = str(uuid.uuid4())
        rows = [
            {
                "id": "c1",
                "document_id": doc_id,
                "chunk_index": 0,
                "content": "First match",
                "metadata": {"file_name": "handbook.pdf", "page": 4},
                "file_name": "handbook.pdf",
                "similarity": 0.88,
            },
            {
                # Duplicate (document_id, chunk_index)
                "id": "c1-dup",
                "document_id": doc_id,
                "chunk_index": 0,
                "content": "First match",
                "metadata": {"file_name": "handbook.pdf", "page": 4},
                "file_name": "handbook.pdf",
                "similarity": 0.85,
            },
            {
                # Below threshold
                "id": "c2",
                "document_id": doc_id,
                "chunk_index": 1,
                "content": "Weak match",
                "metadata": {"file_name": "handbook.pdf", "page": 5},
                "file_name": "handbook.pdf",
                "similarity": 0.40,
            },
        ]

        with patch("app.services.retrieval.embed_query", AsyncMock(return_value=[0.1] * 768)), \
             patch("app.services.retrieval.similarity_search", AsyncMock(return_value=rows)):
            chunks = await retrieve_relevant_chunks(
                "What is the policy?",
                user_id=str(uuid.uuid4()),
                threshold=0.70,
            )

        assert len(chunks) == 1
        assert chunks[0].page == 4
        assert chunks[0].file_name == "handbook.pdf"
        assert chunks[0].similarity == 0.88


class TestRAGUnit:
    def test_validate_citations_strips_out_of_range_sources(self):
        text = "Policy requires approval [Source 1] and review [Source 99]."
        cleaned = validate_citations(text, max_source_index=2)
        assert "[Source 1]" in cleaned
        assert "[Source 99]" not in cleaned

    @pytest.mark.asyncio
    async def test_no_context_returns_honest_fallback_without_calling_llm(self):
        mock_llm = AsyncMock()
        with patch("app.rag.retrieve_relevant_chunks", AsyncMock(return_value=[])), \
             patch("app.rag.generate_response_with_metadata", mock_llm):
            res = await rag_answer(
                question="What is the secret Mars budget?",
                user_id=str(uuid.uuid4()),
                conversation_history=[],
            )

        assert res["answer"] == NO_CONTEXT_MESSAGE
        assert res["sources"] == []
        assert res["retrieved_count"] == 0
        assert res["grounded"] is False
        mock_llm.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_grounded_rag_builds_citations_and_passes_history(self):
        doc_id = str(uuid.uuid4())
        fake_chunks = [
            RetrievedChunk(
                chunk_id="ch-1",
                document_id=doc_id,
                file_name="security.pdf",
                chunk_index=2,
                page=7,
                content="Production changes require dual approval.",
                similarity=0.91,
                metadata={"file_name": "security.pdf", "page": 7},
            )
        ]
        llm_output = LLMResult(
            content="Production changes require dual approval [Source 1] [Source 5].",
            model="gemini-2.5-flash",
            usage=TokenUsage(input_tokens=40, output_tokens=12, total_tokens=52, model="gemini-2.5-flash"),
            finish_reason="STOP",
        )
        mock_llm = AsyncMock(return_value=llm_output)

        with patch("app.rag.retrieve_relevant_chunks", AsyncMock(return_value=fake_chunks)), \
             patch("app.rag.generate_response_with_metadata", mock_llm):
            res = await rag_answer(
                question="What is needed for production changes?",
                user_id=str(uuid.uuid4()),
                conversation_history=[{"role": "user", "content": "Previous turn"}],
            )

        assert res["grounded"] is True
        assert res["retrieved_count"] == 1
        assert "[Source 1]" in res["answer"]
        assert "[Source 5]" not in res["answer"]
        assert res["sources"][0]["page"] == 7
        assert res["sources"][0]["file_name"] == "security.pdf"
        assert res["usage"]["total_tokens"] == 52

        # Verify history + context were passed to LLM
        sent_messages = mock_llm.call_args.args[0]
        assert any("Previous turn" in m["content"] for m in sent_messages)
        assert any("page 7" in m["content"] for m in sent_messages)


# ------------------------------------------------------------------ #
# Live End-to-End RAG Integration Test
# ------------------------------------------------------------------ #
@pytest.mark.live
@pytest.mark.asyncio
async def test_live_end_to_end_rag_with_citations_and_isolation():
    get_settings.cache_clear()
    get_supabase_service_client.cache_clear()
    get_llm_provider.cache_clear()
    get_embedding_provider.cache_clear()

    client = get_supabase_service_client()
    conn = await _get_conn()
    doc_sec_id = str(uuid.uuid4())
    doc_travel_id = str(uuid.uuid4())
    user_a = None
    user_b = str(uuid.uuid4())

    try:
        row = await conn.fetchrow("SELECT id FROM auth.users LIMIT 1;")
        if row:
            user_a = str(row["id"])
        else:
            created = client.auth.admin.create_user(
                {
                    "email": f"rag_{uuid.uuid4().hex[:8]}@example.com",
                    "password": "TestPassword123!",
                    "email_confirm": True,
                }
            )
            user_a = created.user.id

        # Insert two indexed documents for User A
        for did, fname in [
            (doc_sec_id, "atlas_security_handbook.pdf"),
            (doc_travel_id, "atlas_travel_policy.txt"),
        ]:
            await conn.execute(
                """
                INSERT INTO documents (id, user_id, file_name, storage_path, file_type, file_size, status, total_chunks)
                VALUES ($1, $2, $3, $4, 'application/pdf', 512, 'indexed', 1);
                """,
                did,
                user_a,
                fname,
                f"{user_a}/{did}",
            )

        texts = [
            "Policy Code SEC-402 mandates human approval before any production database schema migration.",
            "Employees may expense up to $75 per day for business travel meals.",
        ]
        vecs = await embed_texts(texts)

        await store_chunks(
            doc_sec_id,
            user_a,
            [
                {
                    "chunk_index": 0,
                    "content": texts[0],
                    "embedding": vecs[0],
                    "metadata": {"file_name": "atlas_security_handbook.pdf", "page": 3},
                }
            ],
        )
        await store_chunks(
            doc_travel_id,
            user_a,
            [
                {
                    "chunk_index": 0,
                    "content": texts[1],
                    "embedding": vecs[1],
                    "metadata": {"file_name": "atlas_travel_policy.txt"},
                }
            ],
        )

        # 1. Grounded RAG query as User A
        res = await rag_answer(
            question="Which policy code requires human approval for production database migrations?",
            user_id=user_a,
            conversation_history=[],
            document_ids=[doc_sec_id, doc_travel_id],
            threshold=0.65,
        )
        assert res["grounded"] is True
        assert res["retrieved_count"] >= 1
        assert "SEC-402" in res["answer"]
        assert res["sources"][0]["file_name"] == "atlas_security_handbook.pdf"
        assert res["sources"][0]["page"] == 3
        assert res["sources"][0]["similarity"] >= 0.65

        # 2. Scoped strictly to unrelated travel document -> no context
        res_scoped = await rag_answer(
            question="Which policy code requires human approval for production database migrations?",
            user_id=user_a,
            conversation_history=[],
            document_ids=[doc_travel_id],
            threshold=0.65,
        )
        assert res_scoped["grounded"] is False
        assert res_scoped["retrieved_count"] == 0
        assert res_scoped["answer"] == NO_CONTEXT_MESSAGE

        # 3. Cross-user isolation: User B gets 0 results
        res_user_b = await rag_answer(
            question="Which policy code requires human approval for production database migrations?",
            user_id=user_b,
            conversation_history=[],
            threshold=0.50,
        )
        assert res_user_b["grounded"] is False
        assert res_user_b["retrieved_count"] == 0

    finally:
        if user_a:
            await delete_document_chunks(doc_sec_id, user_a)
            await delete_document_chunks(doc_travel_id, user_a)
            await conn.execute("DELETE FROM documents WHERE id = ANY($1::uuid[]);", [doc_sec_id, doc_travel_id])
        await conn.close()
