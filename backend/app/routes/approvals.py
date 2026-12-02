"""
ATLAS Enterprise AI — Approval routes
GET  /api/approvals
GET  /api/approvals/{approval_id}
POST /api/approvals/{approval_id}/decision
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query

from app.auth import CurrentUser
from app.schemas.approval import (
    ApprovalDecisionRequest,
    ApprovalListResponse,
    ApprovalRecord,
    ApprovalStatus,
)
from app.services.approval_service import (
    get_user_approval,
    list_user_approvals,
    process_approval_decision,
)

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


@router.get("", response_model=ApprovalListResponse)
async def list_approvals(
    user: CurrentUser,
    status_filter: ApprovalStatus | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
):
    return list_user_approvals(
        user_id=user["id"],
        status_filter=status_filter,
        limit=limit,
    )


@router.get("/{approval_id}", response_model=ApprovalRecord)
async def get_approval(approval_id: UUID, user: CurrentUser):
    return get_user_approval(approval_id=str(approval_id), user_id=user["id"])


@router.post("/{approval_id}/decision", response_model=ApprovalRecord)
async def decide_approval(
    approval_id: UUID,
    payload: ApprovalDecisionRequest,
    user: CurrentUser,
):
    return await process_approval_decision(
        approval_id=str(approval_id),
        user_id=user["id"],
        decision=payload.decision,
        comment=payload.comment,
    )
