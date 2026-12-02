"""
ATLAS Enterprise AI — Document processor service
Handles text extraction (with page metadata), normalization, overlapping chunking,
batched embedding generation, and idempotent vector storage.
"""

from __future__ import annotations

import io
import re
import unicodedata
import uuid
from pathlib import PurePosixPath
from typing import Any

from app.config import get_settings
from app.db import get_supabase_service_client
from app.embeddings import embed_texts
from app.observability import get_logger, tracer
from app.storage import download_document
from app.vector import delete_document_chunks, store_chunks

logger = get_logger(__name__)

EMBEDDING_BATCH_SIZE = 50


# ------------------------------------------------------------------ #
# Normalization & Text extraction
# ------------------------------------------------------------------ #
def normalize_text(text: str) -> str:
    """Normalise Unicode and strip non-printable control characters."""
    normalized = unicodedata.normalize("NFKC", text)
    # Remove control characters except standard whitespace (\n, \r, \t)
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", normalized)
    return " ".join(cleaned.split())


def extract_pdf_pages(file_bytes: bytes) -> list[dict[str, Any]]:
    """Extract normalized text per page from a PDF document."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(file_bytes))
    pages: list[dict[str, Any]] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append({"page": idx, "text": text})
    return pages


def extract_text_from_pdf(file_bytes: bytes) -> str:
    return "\n".join(p["text"] for p in extract_pdf_pages(file_bytes))


def extract_text_from_docx(file_bytes: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(file_bytes))
    parts = [para.text for para in doc.paragraphs if para.text.strip()]
    # Include table cell text so structured business docs aren't missed
    for table in doc.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if row_text:
                parts.append(row_text)
    return "\n".join(parts)


def extract_text_from_txt(file_bytes: bytes) -> str:
    return file_bytes.decode("utf-8", errors="replace")


def extract_text(file_bytes: bytes, file_type: str, file_name: str) -> str:
    ext = PurePosixPath(file_name).suffix.lower()
    if ext == ".pdf" or "pdf" in file_type:
        return extract_text_from_pdf(file_bytes)
    if ext == ".docx" or "wordprocessingml" in file_type:
        return extract_text_from_docx(file_bytes)
    return extract_text_from_txt(file_bytes)


def extract_sections(file_bytes: bytes, file_type: str, file_name: str) -> list[dict[str, Any]]:
    """
    Extract sections preserving page numbers when available (PDF),
    otherwise returning a single section with page=None.
    """
    ext = PurePosixPath(file_name).suffix.lower()
    if ext == ".pdf" or "pdf" in file_type:
        return extract_pdf_pages(file_bytes)
    text = extract_text(file_bytes, file_type, file_name)
    if not text.strip():
        return []
    return [{"page": None, "text": text}]


# ------------------------------------------------------------------ #
# Chunking
# ------------------------------------------------------------------ #
def chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Sliding-window character chunker with whitespace normalization."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be >= 0 and < chunk_size")

    normalized = normalize_text(text)
    if not normalized:
        return []

    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(start + chunk_size, len(normalized))
        chunks.append(normalized[start:end])
        if end == len(normalized):
            break
        start += chunk_size - overlap
    return chunks


def build_chunk_payloads(
    sections: list[dict[str, Any]],
    file_name: str,
    document_id: str,
    chunk_size: int,
    overlap: int,
) -> list[dict[str, Any]]:
    """Split extracted sections into chunk metadata dictionaries."""
    payloads: list[dict[str, Any]] = []
    chunk_idx = 0
    for section in sections:
        page = section.get("page")
        for piece in chunk_text(section.get("text", ""), chunk_size=chunk_size, overlap=overlap):
            metadata: dict[str, Any] = {
                "file_name": file_name,
                "document_id": document_id,
            }
            if page is not None:
                metadata["page"] = page
            payloads.append(
                {
                    "chunk_index": chunk_idx,
                    "content": piece,
                    "metadata": metadata,
                }
            )
            chunk_idx += 1
    return payloads


# ------------------------------------------------------------------ #
# Main ingestion entry point (idempotent)
# ------------------------------------------------------------------ #
async def ingest_document(document_id: str, user_id: str) -> None:
    settings = get_settings()
    client = get_supabase_service_client()

    # Fetch metadata and enforce ownership first
    doc_resp = (
        client.table("documents")
        .select("*")
        .eq("id", document_id)
        .eq("user_id", user_id)
        .maybe_single()
        .execute()
    )
    if not doc_resp or not doc_resp.data:
        logger.warning("ingestion_document_not_found", document_id=document_id, user_id=user_id)
        return

    doc = doc_resp.data

    # Mark as processing
    client.table("documents").update(
        {"status": "processing", "error_message": None}
    ).eq("id", document_id).eq("user_id", user_id).execute()
    logger.info("ingestion_started", document_id=document_id, user_id=user_id)

    try:
        with tracer().trace("document.ingest", document_id=document_id, user_id=user_id) as span:
            # 1. Download from private storage
            file_bytes = download_document(doc["storage_path"])

            # 2. Extract text sections (preserving PDF page numbers)
            sections = extract_sections(file_bytes, doc["file_type"], doc["file_name"])
            if not sections:
                raise ValueError("No text could be extracted from the document.")

            # 3. Chunk sections
            chunk_payloads = build_chunk_payloads(
                sections=sections,
                file_name=doc["file_name"],
                document_id=document_id,
                chunk_size=settings.chunk_size,
                overlap=settings.chunk_overlap,
            )
            if not chunk_payloads:
                raise ValueError("Document produced zero non-empty text chunks.")

            # 4. Generate embeddings in bounded batches
            texts = [c["content"] for c in chunk_payloads]
            vectors: list[list[float]] = []
            for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
                batch = texts[start : start + EMBEDDING_BATCH_SIZE]
                vectors.extend(await embed_texts(batch))

            if len(vectors) != len(chunk_payloads):
                raise RuntimeError("Embedding count mismatch during document ingestion.")

            for payload, vec in zip(chunk_payloads, vectors):
                payload["embedding"] = vec

            # 5. Idempotency: remove any existing chunks before storing new ones
            await delete_document_chunks(document_id, user_id)

            # 6. Persist chunks + vectors in pgvector
            stored = await store_chunks(document_id, user_id, chunk_payloads)
            if stored != len(chunk_payloads):
                raise RuntimeError(
                    f"Expected to store {len(chunk_payloads)} chunks, stored {stored}."
                )
            span.set_attribute("total_chunks", stored)

            # 7. Mark document Indexed ONLY after vector storage succeeded
            client.table("documents").update(
                {
                    "status": "indexed",
                    "total_chunks": stored,
                    "error_message": None,
                }
            ).eq("id", document_id).eq("user_id", user_id).execute()

            # 8. Record audit event
            client.table("audit_events").insert(
                {
                    "id": str(uuid.uuid4()),
                    "user_id": user_id,
                    "event_type": "document_indexed",
                    "description": f"Indexed document '{doc['file_name']}' ({stored} chunks)",
                    "metadata": {"document_id": document_id, "total_chunks": stored},
                }
            ).execute()

            logger.info(
                "ingestion_complete",
                document_id=document_id,
                user_id=user_id,
                chunks=stored,
            )

    except Exception as exc:
        logger.error(
            "ingestion_failed",
            document_id=document_id,
            user_id=user_id,
            reason=str(exc),
        )
        client.table("documents").update(
            {"status": "failed", "error_message": str(exc)[:500]}
        ).eq("id", document_id).eq("user_id", user_id).execute()

        try:
            client.table("audit_events").insert(
                {
                    "id": str(uuid.uuid4()),
                    "user_id": user_id,
                    "event_type": "document_ingestion_failed",
                    "description": f"Ingestion failed for '{doc.get('file_name', document_id)}'",
                    "metadata": {"document_id": document_id, "error": str(exc)[:300]},
                }
            ).execute()
        except Exception:
            pass
