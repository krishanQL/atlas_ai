"""
ATLAS Enterprise AI — Tests: Gemini LLM & Embedding Integration
Includes mocked unit tests for modular provider swap & dimension checks,
plus live integration tests against the configured Gemini API key.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from dotenv import load_dotenv

from app.config import get_settings
from app.embeddings import (
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    embed_query,
    embed_texts,
    get_embedding_provider,
    verify_embedding_dimension,
)
from app.llm import (
    LLMProvider,
    LLMResult,
    TokenUsage,
    generate_response,
    generate_response_with_metadata,
    get_llm_provider,
    stream_response,
)

# Load .env for live integration tests
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)
get_settings.cache_clear()
get_llm_provider.cache_clear()
get_embedding_provider.cache_clear()


# ------------------------------------------------------------------ #
# Unit tests (mocked / custom provider swap)
# ------------------------------------------------------------------ #
class _CustomMockLLMProvider:
    async def generate(self, messages, temperature=0.3) -> LLMResult:
        return LLMResult(
            content=f"mocked reply to: {messages[-1]['content']}",
            model="custom-mock-model",
            usage=TokenUsage(input_tokens=10, output_tokens=5, total_tokens=15, model="custom-mock-model"),
            finish_reason="STOP",
        )

    async def stream(self, messages, temperature=0.3):
        for token in ["mocked ", "stream ", "reply"]:
            yield token


class _CustomMockEmbeddingProvider:
    def __init__(self, dim: int = 768) -> None:
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * self._dim for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [0.2] * self._dim


class TestModularProvidersUnit:
    @pytest.mark.asyncio
    async def test_custom_llm_provider_protocol_and_metadata(self):
        custom = _CustomMockLLMProvider()
        assert isinstance(custom, LLMProvider)

        result = await generate_response_with_metadata(
            [{"role": "user", "content": "hello"}],
            provider=custom,
        )
        assert result.content == "mocked reply to: hello"
        assert result.usage is not None
        assert result.usage.total_tokens == 15
        assert result.model == "custom-mock-model"

        text = await generate_response([{"role": "user", "content": "hi"}], provider=custom)
        assert text == "mocked reply to: hi"

    @pytest.mark.asyncio
    async def test_custom_llm_provider_streaming(self):
        custom = _CustomMockLLMProvider()
        chunks = [c async for c in stream_response([{"role": "user", "content": "hi"}], provider=custom)]
        assert "".join(chunks) == "mocked stream reply"

    @pytest.mark.asyncio
    async def test_custom_embedding_provider_protocol_and_empty_list(self):
        custom = _CustomMockEmbeddingProvider(dim=768)
        assert isinstance(custom, EmbeddingProvider)

        assert await embed_texts([], provider=custom) == []
        vecs = await embed_texts(["doc one", "doc two"], provider=custom)
        assert len(vecs) == 2
        assert len(vecs[0]) == 768

        qvec = await embed_query("query", provider=custom)
        assert len(qvec) == 768

    @pytest.mark.asyncio
    async def test_embedding_dimension_mismatch_raises(self):
        provider = GeminiEmbeddingProvider(
            model_name="models/gemini-embedding-001",
            api_key="fake-key",
            expected_dimension=768,
        )
        # Simulate provider returning wrong dimension (e.g. 3072 instead of 768)
        provider._client = MagicMock()
        provider._client.aembed_query = AsyncMock(return_value=[0.01] * 3072)

        with pytest.raises(ValueError, match="Embedding dimension mismatch"):
            await provider.embed_query("test mismatch")


# ------------------------------------------------------------------ #
# Live Gemini API integration tests
# ------------------------------------------------------------------ #
@pytest.mark.live
class TestLiveGeminiIntegration:
    @pytest.mark.asyncio
    async def test_live_gemini_llm_generation_and_token_metadata(self):
        get_settings.cache_clear()
        get_llm_provider.cache_clear()

        result = await generate_response_with_metadata(
            [
                {"role": "system", "content": "You are concise. Reply with only the word ATLAS_READY."},
                {"role": "user", "content": "Confirm readiness."},
            ],
            temperature=0.0,
        )
        assert "ATLAS_READY" in result.content
        assert result.usage is not None
        assert result.usage.input_tokens > 0
        assert result.usage.output_tokens > 0
        assert result.usage.total_tokens >= result.usage.input_tokens

    @pytest.mark.asyncio
    async def test_live_gemini_llm_streaming(self):
        get_settings.cache_clear()
        get_llm_provider.cache_clear()

        chunks = [
            chunk
            async for chunk in stream_response(
                [{"role": "user", "content": "Reply with exactly: STREAM_OK"}],
                temperature=0.0,
            )
        ]
        assert len(chunks) >= 1
        assert "STREAM_OK" in "".join(chunks)

    @pytest.mark.asyncio
    async def test_live_gemini_embeddings_and_dimension_validation(self):
        get_settings.cache_clear()
        get_embedding_provider.cache_clear()

        settings = get_settings()
        verified_dim = await verify_embedding_dimension()
        assert verified_dim == settings.embedding_dimension == 768

        doc_vecs = await embed_texts(
            [
                "ATLAS Enterprise AI supports retrieval-augmented generation.",
                "PostgreSQL with pgvector stores 768-dimensional embeddings.",
            ]
        )
        assert len(doc_vecs) == 2
        assert all(len(v) == settings.embedding_dimension for v in doc_vecs)

        query_vec = await embed_query("How does ATLAS store embeddings?")
        assert len(query_vec) == settings.embedding_dimension
