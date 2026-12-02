"""
ATLAS Enterprise AI — Pydantic schemas: Document
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


DocumentStatus = Literal["uploaded", "processing", "indexed", "failed"]


class DocumentRecord(BaseModel):
    id: str
    user_id: str
    file_name: str
    storage_path: str
    file_type: str
    file_size: int
    content_hash: str | None = None
    status: DocumentStatus
    error_message: str | None = None
    total_chunks: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class DocumentUploadResponse(BaseModel):
    document_id: str
    file_name: str
    status: DocumentStatus
    content_hash: str | None = None


class DocumentListResponse(BaseModel):
    documents: list[DocumentRecord]
    total: int
