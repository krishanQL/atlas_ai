"""
ATLAS Enterprise AI — Retrieval service
Validates queries, generates query embeddings, performs user-isolated
pgvector similarity search, and applies relevance filtering & deduplication.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.embeddings import embed_query
from app.guardrails import GuardrailError, validate_input
from app.observability import get_logger, tracer
from app.vector import similarity_search

logger = get_logger(__name__)


@dataclass(frozen=True)
class RetrievedChunk:
    """Normalized retrieved chunk ready for RAG context assembly and citations."""

    chunk_id: str
    document_id: str
    file_name: str
    chunk_index: int | None
    page: int | None
    content: str
    similarity: float
    metadata: dict[str, Any] = field(default_factory=dict)


async def retrieve_relevant_chunks(
    question: str,
    user_id: str,
    document_ids: list[str] | None = None,
    top_k: int | None = None,
    threshold: float | None = None,
) -> list[RetrievedChunk]:
    """
    Validate the query, embed it, search pgvector for user-owned indexed chunks,
    and return deduplicated, relevance-filtered chunks sorted descending by score.
    """
    cleaned_query = validate_input(question)
    if not cleaned_query:
        raise GuardrailError("Query must not be empty.", code="empty_input")

    settings = get_settings()
    effective_top_k = top_k or settings.rag_top_k
    effective_threshold = (
        threshold if threshold is not None else settings.rag_similarity_threshold
    )

    start = time.perf_counter()
    with tracer().trace("rag.retrieve", user_id=user_id, top_k=effective_top_k) as span:
        query_embedding = await embed_query(cleaned_query)

        raw_rows = await similarity_search(
            query_embedding=query_embedding,
            user_id=user_id,
            document_ids=document_ids,
            top_k=effective_top_k,
            threshold=effective_threshold,
        )
        span.set_attribute("raw_hits", len(raw_rows))

    seen_keys: set[tuple[str, int | None]] = set()
    chunks: list[RetrievedChunk] = []

    for row in raw_rows:
        similarity = float(row.get("similarity", 0.0))
        if similarity < effective_threshold:
            continue

        doc_id = str(row.get("document_id", ""))
        chunk_idx = row.get("chunk_index")
        dedup_key = (doc_id, chunk_idx)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        metadata = row.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}

        file_name = str(
            row.get("file_name")
            or metadata.get("file_name")
            or f"Document {doc_id[:8]}"
        )
        raw_page = metadata.get("page")
        page = int(raw_page) if isinstance(raw_page, (int, float)) else None

        chunks.append(
            RetrievedChunk(
                chunk_id=str(row.get("id", "")),
                document_id=doc_id,
                file_name=file_name,
                chunk_index=chunk_idx,
                page=page,
                content=str(row.get("content", "")),
                similarity=round(similarity, 4),
                metadata=metadata,
            )
        )

    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "retrieval_complete",
        user_id=user_id,
        count=len(chunks),
        top_similarity=chunks[0].similarity if chunks else None,
        threshold=effective_threshold,
        duration_ms=duration_ms,
    )
    return chunks
