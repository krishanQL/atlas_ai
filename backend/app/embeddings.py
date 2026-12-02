"""
ATLAS Enterprise AI — Embedding integration (Google Gemini)
Modular provider interface generating dense vector embeddings with strict dimension validation.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Protocol, runtime_checkable

from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.config import get_settings
from app.observability import get_logger

logger = get_logger(__name__)


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Abstract interface for dense text embedding providers."""

    @property
    def dimension(self) -> int: ...

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


def _validate_vector_dimension(vector: list[float], expected_dim: int, context: str) -> None:
    actual = len(vector)
    if actual != expected_dim:
        raise ValueError(
            f"Embedding dimension mismatch ({context}): expected {expected_dim}, got {actual}. "
            "Verify GEMINI_EMBEDDING_MODEL and EMBEDDING_DIMENSION configuration."
        )


class GeminiEmbeddingProvider:
    """Google Gemini implementation of EmbeddingProvider."""

    def __init__(self, model_name: str, api_key: str, expected_dimension: int) -> None:
        self.model_name = model_name
        self._dimension = expected_dimension
        self._client = GoogleGenerativeAIEmbeddings(
            model=model_name,
            google_api_key=api_key,
            output_dimensionality=expected_dimension,
        )

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = await self._client.aembed_documents(
            texts,
            task_type="RETRIEVAL_DOCUMENT",
            output_dimensionality=self._dimension,
        )
        for i, vec in enumerate(vectors):
            _validate_vector_dimension(vec, self._dimension, f"document[{i}]")
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        vector = await self._client.aembed_query(
            text,
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=self._dimension,
        )
        _validate_vector_dimension(vector, self._dimension, "query")
        return vector


@lru_cache(maxsize=1)
def get_embedding_model() -> GoogleGenerativeAIEmbeddings:
    settings = get_settings()
    model = GoogleGenerativeAIEmbeddings(
        model=settings.gemini_embedding_model,
        google_api_key=settings.gemini_api_key,
        output_dimensionality=settings.embedding_dimension,
    )
    logger.info(
        "embedding_model_initialized",
        model=settings.gemini_embedding_model,
        dimension=settings.embedding_dimension,
    )
    return model


@lru_cache(maxsize=1)
def get_embedding_provider() -> EmbeddingProvider:
    settings = get_settings()
    provider = GeminiEmbeddingProvider(
        model_name=settings.gemini_embedding_model,
        api_key=settings.gemini_api_key,
        expected_dimension=settings.embedding_dimension,
    )
    logger.info(
        "embedding_provider_initialized",
        provider="gemini",
        model=settings.gemini_embedding_model,
        dimension=settings.embedding_dimension,
    )
    return provider


async def embed_texts(
    texts: list[str],
    provider: EmbeddingProvider | None = None,
) -> list[list[float]]:
    """Embed a list of document text strings and validate dimensions."""
    if not texts:
        return []
    active_provider = provider or get_embedding_provider()
    vectors = await active_provider.embed_documents(texts)
    logger.debug("embed_texts_complete", count=len(texts), dimension=active_provider.dimension)
    return vectors


async def embed_query(
    text: str,
    provider: EmbeddingProvider | None = None,
) -> list[float]:
    """Embed a single query string and validate its dimension."""
    active_provider = provider or get_embedding_provider()
    vector = await active_provider.embed_query(text)
    return vector


async def verify_embedding_dimension(
    provider: EmbeddingProvider | None = None,
) -> int:
    """
    Verify at runtime that the configured embedding model produces vectors
    matching EMBEDDING_DIMENSION. Returns the verified dimension.
    """
    settings = get_settings()
    vector = await embed_query("dimension verification probe", provider=provider)
    _validate_vector_dimension(vector, settings.embedding_dimension, "probe")
    return len(vector)
