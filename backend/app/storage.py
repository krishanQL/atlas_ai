"""
ATLAS Enterprise AI — Supabase Storage helpers
Manages the private `atlas-documents` bucket.
"""

from __future__ import annotations

import uuid
from pathlib import PurePosixPath

from app.config import get_settings
from app.db import get_supabase_service_client
from app.observability import get_logger

logger = get_logger(__name__)

BUCKET_NAME = "atlas-documents"


def _client():
    return get_supabase_service_client()


def generate_storage_path(user_id: str, filename: str) -> str:
    """Return a unique path scoped to the user."""
    ext = PurePosixPath(filename).suffix
    unique_name = f"{uuid.uuid4().hex}{ext}"
    return f"{user_id}/{unique_name}"


def upload_document(storage_path: str, file_bytes: bytes, content_type: str) -> str:
    """Upload raw bytes to the private bucket. Returns the storage path."""
    _client().storage.from_(BUCKET_NAME).upload(
        path=storage_path,
        file=file_bytes,
        file_options={"content-type": content_type, "upsert": "false"},
    )
    logger.info("storage_upload_complete", path=storage_path)
    return storage_path


def download_document(storage_path: str) -> bytes:
    """Download file bytes from the private bucket."""
    data = _client().storage.from_(BUCKET_NAME).download(storage_path)
    logger.debug("storage_download_complete", path=storage_path)
    return data


def delete_document(storage_path: str) -> None:
    """Remove a file from the private bucket."""
    _client().storage.from_(BUCKET_NAME).remove([storage_path])
    logger.info("storage_delete_complete", path=storage_path)


def ensure_bucket_exists() -> None:
    """Create the private bucket on first run if it does not exist."""
    try:
        buckets = _client().storage.list_buckets()
        names = [b.name for b in buckets]
        if BUCKET_NAME not in names:
            _client().storage.create_bucket(BUCKET_NAME, options={"public": False})
            logger.info("storage_bucket_created", bucket=BUCKET_NAME)
        else:
            logger.debug("storage_bucket_exists", bucket=BUCKET_NAME)
    except Exception as exc:
        logger.error("storage_bucket_check_failed", reason=str(exc))
        raise
