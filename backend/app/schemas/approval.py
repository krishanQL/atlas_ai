"""
ATLAS Enterprise AI — Pydantic schemas: Approval
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


ApprovalStatus = Literal["pending", "approved", "rejected"]


class ApprovalRecord(BaseModel):
    id: str
    user_id: str
    conversation_id: str | None = None
    action_type: str
    action_payload: dict[str, Any] = {}
    reason: str
    status: ApprovalStatus
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime | None = None


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(None, max_length=1000)


class ApprovalListResponse(BaseModel):
    approvals: list[ApprovalRecord]
    total: int
