"""
ATLAS Enterprise AI — Approval Service
Manages human-in-the-loop approval requests, strict backend authorization,
audit logging, and safe post-approval action resumption.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status

from app.db import get_supabase_service_client
from app.memory import save_message
from app.observability import get_logger
from app.schemas.approval import (
    ApprovalListResponse,
    ApprovalRecord,
    ApprovalStatus,
)

logger = get_logger(__name__)


def _record_audit_event(
    user_id: str,
    event_type: str,
    description: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    try:
        client = get_supabase_service_client()
        client.table("audit_events").insert(
            {
                "id": str(uuid.uuid4()),
                "user_id": user_id,
                "event_type": event_type,
                "description": description,
                "metadata": metadata or {},
            }
        ).execute()
    except Exception as exc:
        logger.warning("audit_event_write_failed", event_type=event_type, reason=str(exc))


def create_approval_request(
    user_id: str,
    action_type: str,
    reason: str,
    action_payload: dict[str, Any] | None = None,
    conversation_id: str | None = None,
) -> ApprovalRecord:
    """
    Persist a new pending human-approval request.
    Status is always initialized to 'pending' — an LLM can never pre-approve.
    """
    client = get_supabase_service_client()
    approval_id = str(uuid.uuid4())
    record = {
        "id": approval_id,
        "user_id": user_id,
        "conversation_id": conversation_id,
        "action_type": action_type,
        "action_payload": action_payload or {},
        "reason": reason,
        "status": "pending",
    }
    response = client.table("approvals").insert(record).execute()
    saved = response.data[0] if response.data else record

    _record_audit_event(
        user_id=user_id,
        event_type="approval_requested",
        description=f"Approval requested for '{action_type}'",
        metadata={
            "approval_id": approval_id,
            "action_type": action_type,
            "conversation_id": conversation_id,
        },
    )
    logger.info(
        "approval_requested",
        approval_id=approval_id,
        action_type=action_type,
        user_id=user_id,
    )
    return ApprovalRecord(**saved)


def list_user_approvals(
    user_id: str,
    status_filter: ApprovalStatus | None = None,
    limit: int = 50,
) -> ApprovalListResponse:
    client = get_supabase_service_client()
    query = (
        client.table("approvals")
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .limit(limit)
    )
    if status_filter:
        query = query.eq("status", status_filter)
    response = query.execute()
    approvals = [ApprovalRecord(**row) for row in (response.data or [])]
    return ApprovalListResponse(approvals=approvals, total=len(approvals))


def get_user_approval(approval_id: str, user_id: str) -> ApprovalRecord:
    client = get_supabase_service_client()
    response = (
        client.table("approvals")
        .select("*")
        .eq("id", approval_id)
        .eq("user_id", user_id)
        .maybe_single()
        .execute()
    )
    if not response or not response.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    return ApprovalRecord(**response.data)


async def _resume_after_decision(
    record: dict[str, Any],
    user_id: str,
    decision: str,
    comment: str | None = None,
) -> None:
    """
    Execute post-decision workflow resumption strictly after backend authorization
    and database state transition succeed.
    """
    approval_id = str(record["id"])
    action_type = record["action_type"]
    conversation_id = record.get("conversation_id")

    if decision == "approved":
        _record_audit_event(
            user_id=user_id,
            event_type="approval_action_executed",
            description=f"Authorized action '{action_type}' resumed after human approval",
            metadata={
                "approval_id": approval_id,
                "action_type": action_type,
                "action_payload": record.get("action_payload", {}),
                "comment": comment,
            },
        )
        resumption_note = (
            f"Human approval granted for action `{action_type}` (approval ID: `{approval_id}`). "
            "The action has been authorized and recorded."
        )
    else:
        _record_audit_event(
            user_id=user_id,
            event_type="approval_action_rejected",
            description=f"Action '{action_type}' cancelled after human rejection",
            metadata={
                "approval_id": approval_id,
                "action_type": action_type,
                "comment": comment,
            },
        )
        resumption_note = (
            f"Human approval was rejected for action `{action_type}` (approval ID: `{approval_id}`). "
            "No consequential changes were executed."
        )

    if conversation_id:
        try:
            save_message(
                conversation_id=str(conversation_id),
                user_id=user_id,
                role="assistant",
                content=resumption_note,
                metadata={
                    "approval_id": approval_id,
                    "approval_decision": decision,
                    "action_type": action_type,
                },
            )
        except Exception as exc:
            logger.warning(
                "approval_resumption_message_failed",
                approval_id=approval_id,
                reason=str(exc),
            )


async def process_approval_decision(
    approval_id: str,
    user_id: str,
    decision: str,
    comment: str | None = None,
) -> ApprovalRecord:
    """
    Authorize, validate, persist, and resume an approval decision.
    - Only the owning user can decide on their approval resource.
    - Only 'pending' requests may transition to 'approved' or 'rejected'.
    """
    client = get_supabase_service_client()

    existing = (
        client.table("approvals")
        .select("*")
        .eq("id", approval_id)
        .eq("user_id", user_id)
        .maybe_single()
        .execute()
    )
    if not existing or not existing.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")

    record = existing.data
    if record["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval is already '{record['status']}'.",
        )

    reviewed_at = datetime.now(timezone.utc).isoformat()
    update_resp = (
        client.table("approvals")
        .update(
            {
                "status": decision,
                "reviewed_by": user_id,
                "reviewed_at": reviewed_at,
            }
        )
        .eq("id", approval_id)
        .eq("user_id", user_id)
        .eq("status", "pending")
        .execute()
    )
    if not update_resp.data:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approval was already processed.",
        )

    _record_audit_event(
        user_id=user_id,
        event_type="approval_decision",
        description=f"Approval {approval_id} {decision}",
        metadata={
            "approval_id": approval_id,
            "decision": decision,
            "comment": comment,
        },
    )

    await _resume_after_decision(record=record, user_id=user_id, decision=decision, comment=comment)

    updated = (
        client.table("approvals")
        .select("*")
        .eq("id", approval_id)
        .eq("user_id", user_id)
        .single()
        .execute()
    )
    logger.info(
        "approval_decided",
        approval_id=approval_id,
        decision=decision,
        user_id=user_id,
    )
    return ApprovalRecord(**updated.data)
