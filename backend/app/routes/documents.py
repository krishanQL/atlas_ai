"""
ATLAS Enterprise AI — Document routes
POST   /api/documents/upload
GET    /api/documents
GET    /api/documents/{document_id}
DELETE /api/documents/{document_id}
POST   /api/documents/{document_id}/ingest
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import PurePosixPath
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile, status

from app.auth import CurrentUser
from app.db import get_supabase_service_client
from app.guardrails import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    MAX_FILE_SIZE_BYTES,
    GuardrailError,
    validate_file,
    validate_file_content,
)
from app.observability import get_logger
from app.rate_limit import enforce_rate_limit
from app.schemas.document import DocumentListResponse, DocumentRecord, DocumentUploadResponse
from app.storage import generate_storage_path, upload_document
from app.worker.ingest import enqueue_ingestion

router = APIRouter(prefix="/api/documents", tags=["documents"])
logger = get_logger(__name__)

_READ_CHUNK_SIZE = 1024 * 1024  # 1 MB bounded stream chunks


async def _read_bounded_upload(file: UploadFile) -> tuple[bytes, str]:
    """
    Stream upload in bounded chunks to prevent oversized files from exhausting memory.
    Returns (file_bytes, sha256_hex).
    """
    hasher = hashlib.sha256()
    buffer = bytearray()
    total = 0

    while True:
        chunk = await file.read(_READ_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_FILE_SIZE_BYTES:
            raise GuardrailError(
                f"File size exceeds maximum of {MAX_FILE_SIZE_BYTES:,} bytes.",
                code="file_too_large",
            )
        buffer.extend(chunk)
        hasher.update(chunk)

    return bytes(buffer), hasher.hexdigest()


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_rate_limit)],
)
async def upload_doc(
    user: CurrentUser,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
):
    filename = file.filename or "upload"
    content_type = file.content_type or "application/octet-stream"

    # Pre-validate extension and MIME before buffering stream
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type '{ext}' is not supported. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )
    if content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"MIME type '{content_type}' is not allowed.",
        )

    try:
        file_bytes, content_hash = await _read_bounded_upload(file)
        validate_file(filename, content_type, len(file_bytes))
        validate_file_content(filename, content_type, file_bytes)
    except GuardrailError as e:
        code = status.HTTP_413_CONTENT_TOO_LARGE if e.code == "file_too_large" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=str(e))

    client = get_supabase_service_client()

    # Prevent duplicate ingestion for identical content owned by this user
    existing = (
        client.table("documents")
        .select("id, status, file_name")
        .eq("user_id", user["id"])
        .eq("content_hash", content_hash)
        .neq("status", "failed")
        .limit(1)
        .execute()
    )
    if existing.data:
        dup = existing.data[0]
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Document '{dup['file_name']}' with identical content already exists (id: {dup['id']}, status: {dup['status']}).",
        )

    doc_id = str(uuid.uuid4())
    storage_path = generate_storage_path(user["id"], filename)

    # Upload to private Supabase Storage
    upload_document(storage_path, file_bytes, content_type)

    # Insert document metadata (rollback storage object on DB failure)
    record = {
        "id": doc_id,
        "user_id": user["id"],
        "file_name": filename,
        "storage_path": storage_path,
        "file_type": content_type,
        "file_size": len(file_bytes),
        "content_hash": content_hash,
        "status": "uploaded",
        "total_chunks": 0,
    }
    try:
        client.table("documents").insert(record).execute()
    except Exception:
        from app.storage import delete_document as storage_delete

        try:
            storage_delete(storage_path)
        except Exception:
            pass
        raise

    # Queue background ingestion
    enqueue_ingestion(background_tasks, doc_id, user["id"])

    logger.info(
        "document_uploaded",
        document_id=doc_id,
        user_id=user["id"],
        size=len(file_bytes),
    )
    return DocumentUploadResponse(
        document_id=doc_id,
        file_name=filename,
        status="uploaded",
        content_hash=content_hash,
    )


@router.get("", response_model=DocumentListResponse)
async def list_documents(user: CurrentUser):
    client = get_supabase_service_client()
    response = (
        client.table("documents")
        .select("*")
        .eq("user_id", user["id"])
        .order("created_at", desc=True)
        .execute()
    )
    docs = [DocumentRecord(**row) for row in (response.data or [])]
    return DocumentListResponse(documents=docs, total=len(docs))


@router.get("/{document_id}", response_model=DocumentRecord)
async def get_document(document_id: UUID, user: CurrentUser):
    client = get_supabase_service_client()
    response = (
        client.table("documents")
        .select("*")
        .eq("id", str(document_id))
        .eq("user_id", user["id"])
        .maybe_single()
        .execute()
    )
    if not response or not response.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return DocumentRecord(**response.data)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document_id: UUID, user: CurrentUser):
    from app.storage import delete_document as storage_delete
    from app.vector import delete_document_chunks

    doc_id_str = str(document_id)
    client = get_supabase_service_client()
    response = (
        client.table("documents")
        .select("storage_path")
        .eq("id", doc_id_str)
        .eq("user_id", user["id"])
        .maybe_single()
        .execute()
    )
    if not response or not response.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    storage_path = response.data["storage_path"]

    # Delete chunks, storage file, and DB record
    await delete_document_chunks(doc_id_str, user["id"])
    storage_delete(storage_path)
    client.table("documents").delete().eq("id", doc_id_str).eq("user_id", user["id"]).execute()

    logger.info("document_deleted", document_id=doc_id_str, user_id=user["id"])


@router.post("/{document_id}/ingest", status_code=status.HTTP_202_ACCEPTED)
async def retry_ingest(
    document_id: UUID,
    user: CurrentUser,
    background_tasks: BackgroundTasks,
    force: bool = Query(False, description="Force re-indexing of an already indexed document"),
):
    doc_id_str = str(document_id)
    client = get_supabase_service_client()
    response = (
        client.table("documents")
        .select("id, status")
        .eq("id", doc_id_str)
        .eq("user_id", user["id"])
        .maybe_single()
        .execute()
    )
    if not response or not response.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    current_status = response.data["status"]
    if current_status == "processing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document ingestion is already in progress.",
        )
    if current_status == "indexed" and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is already indexed. Pass force=true to re-index.",
        )

    enqueue_ingestion(background_tasks, doc_id_str, user["id"])
    return {"message": "Ingestion queued.", "document_id": doc_id_str}
