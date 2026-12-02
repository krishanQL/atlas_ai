"""
ATLAS Enterprise AI — Pydantic schemas: Metrics
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class DocumentMetrics(BaseModel):
    total: int
    indexed: int
    failed: int
    total_chunks: int


class ConversationMetrics(BaseModel):
    total: int
    total_messages: int


class ApprovalMetrics(BaseModel):
    pending: int
    total: int


class FeedbackMetrics(BaseModel):
    thumbs_up: int
    thumbs_down: int
    total: int


class UsageMetrics(BaseModel):
    ai_requests: int = 0
    retrieval_hits: int = 0
    total_tokens: int | None = None
    average_latency_ms: float | None = None
    error_rate: float | None = None


class ActivityEvent(BaseModel):
    id: str
    event_type: str
    description: str
    created_at: datetime | None = None


class MetricsResponse(BaseModel):
    documents: DocumentMetrics
    conversations: ConversationMetrics
    approvals: ApprovalMetrics
    feedback: FeedbackMetrics
    usage: UsageMetrics
    recent_activity: list[ActivityEvent] = []
