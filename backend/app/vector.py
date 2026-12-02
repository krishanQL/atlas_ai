"""
ATLAS Enterprise AI — pgvector operations
All vector storage and similarity search is centralised here.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

import asyncpg

from app.config import get_settings
from app.observability import get_logger

logger = get_logger(__name__)


async def _get_conn() -> asyncpg.Connection:
    settings = get_settings()
    db_url = settings.supabase_db_url.strip()

    # Parse components to handle special characters (e.g. %) in passwords cleanly
    url_match = re.match(r"^postgres(?:ql)?://([^:]+):(.*)@([^:/]+)(?::(\d+))?/(.+)$", db_url)
    if url_match:
        db_user, db_pass, db_host, db_port, db_name = url_match.groups()
        if "?" in db_name:
            db_name = db_name.split("?")[0]
        port = int(db_port) if db_port else 5432
        try:
            return await asyncpg.connect(
                user=db_user,
                password=db_pass,
                host=db_host,
                port=port,
                database=db_name,
                ssl="require",
                statement_cache_size=0,
            )
        except Exception:
            return await asyncpg.connect(
                user=db_user,
                password=db_pass,
                host=db_host,
                port=port,
                database=db_name,
                statement_cache_size=0,
            )

    try:
        return await asyncpg.connect(db_url, ssl="require", statement_cache_size=0)
    except Exception:
        return await asyncpg.connect(db_url, statement_cache_size=0)


async def store_chunks(
    document_id: str,
    user_id: str,
    chunks: list[dict[str, Any]],
) -> int:
    """
    Persist document chunks with their embeddings.
    chunks: list of {"chunk_index": int, "content": str, "embedding": list[float], "metadata": dict}
    Returns the number of rows inserted.
    """
    if not chunks:
        return 0

    settings = get_settings()
    conn = await _get_conn()
    try:
        rows = []
        for c in chunks:
            rows.append(
                (
                    str(uuid.uuid4()),
                    document_id,
                    user_id,
                    c["chunk_index"],
                    c["content"],
                    json.dumps(c["embedding"]),      # stored as vector
                    json.dumps(c.get("metadata", {})),
                )
            )

        # Build parameterised INSERT using pgvector cast
        await conn.executemany(
            """
            INSERT INTO document_chunks
                (id, document_id, user_id, chunk_index, content, embedding, metadata)
            VALUES ($1, $2, $3, $4, $5, $6::vector, $7::jsonb)
            ON CONFLICT DO NOTHING
            """,
            rows,
        )
        logger.info("chunks_stored", document_id=document_id, count=len(chunks))
        return len(chunks)
    finally:
        await conn.close()


def _parse_metadata(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


async def similarity_search(
    query_embedding: list[float],
    user_id: str,
    document_ids: list[str] | None = None,
    top_k: int | None = None,
    threshold: float | None = None,
) -> list[dict[str, Any]]:
    """
    Cosine similarity search restricted to indexed documents owned by `user_id`.
    Uses the PostgreSQL `match_document_chunks` function for consistent RLS/index recall.
    """
    settings = get_settings()
    top_k = top_k or settings.rag_top_k
    threshold = threshold if threshold is not None else settings.rag_similarity_threshold

    embedding_str = json.dumps(query_embedding)
    doc_uuids = [str(uuid.UUID(d)) for d in document_ids] if document_ids else None

    conn = await _get_conn()
    try:
        rows = await conn.fetch(
            """
            SELECT
                id,
                document_id,
                chunk_index,
                content,
                metadata,
                file_name,
                similarity
            FROM match_document_chunks(
                $1::vector,
                $2::uuid,
                $3::double precision,
                $4::integer,
                $5::uuid[]
            )
            """,
            embedding_str,
            str(uuid.UUID(user_id)),
            float(threshold),
            int(top_k),
            doc_uuids,
        )
        results: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            meta = _parse_metadata(item.get("metadata"))
            if item.get("file_name") and "file_name" not in meta:
                meta["file_name"] = item["file_name"]
            item["metadata"] = meta
            results.append(item)

        logger.debug(
            "similarity_search_complete",
            user_id=user_id,
            results=len(results),
        )
        return results
    finally:
        await conn.close()


async def delete_document_chunks(document_id: str, user_id: str) -> int:
    """Delete all chunks belonging to a document, enforcing ownership."""
    conn = await _get_conn()
    try:
        result = await conn.execute(
            "DELETE FROM document_chunks WHERE document_id = $1 AND user_id = $2",
            document_id,
            user_id,
        )
        count = int(result.split()[-1])
        logger.info("chunks_deleted", document_id=document_id, count=count)
        return count
    finally:
        await conn.close()
