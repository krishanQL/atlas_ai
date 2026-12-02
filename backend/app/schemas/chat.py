"""
ATLAS Enterprise AI — Pydantic schemas: Chat
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    conversation_id: str | None = None
    document_ids: list[str] | None = None


class SourceCitation(BaseModel):
    index: int
    document_id: str
    chunk_index: int | None
    page: int | None = None
    similarity: float
    file_name: str
    excerpt: str


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: str | None = None
    answer: str
    sources: list[SourceCitation] = []
    retrieved_count: int = 0
    grounded: bool = True
    requires_approval: bool = False
    approval_id: str | None = None


class ConversationSummary(BaseModel):
    conversation_id: str
    last_message: str | None
    message_count: int
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MessageRecord(BaseModel):
    id: str
    role: str
    content: str
    sources: list[dict[str, Any]] = []
    created_at: datetime | None = None
