"""
ATLAS Enterprise AI — Metrics routes
GET /api/metrics
"""

from __future__ import annotations

from fastapi import APIRouter

from app.auth import CurrentUser
from app.db import get_supabase_service_client
from app.observability import get_logger, telemetry_collector
from app.schemas.metrics import (
    ActivityEvent,
    ApprovalMetrics,
    ConversationMetrics,
    DocumentMetrics,
    FeedbackMetrics,
    MetricsResponse,
    UsageMetrics,
)

router = APIRouter(prefix="/api/metrics", tags=["metrics"])
logger = get_logger(__name__)


@router.get("", response_model=MetricsResponse)
async def get_metrics(user: CurrentUser):
    client = get_supabase_service_client()
    uid = user["id"]

    # Document stats
    docs_resp = (
        client.table("documents").select("status", count="exact").eq("user_id", uid).execute()
    )
    doc_rows = docs_resp.data or []
    total_docs = len(doc_rows)
    indexed_docs = sum(1 for d in doc_rows if d.get("status") == "indexed")
    failed_docs = sum(1 for d in doc_rows if d.get("status") == "failed")

    # Chunk count
    chunks_resp = (
        client.table("document_chunks")
        .select("id", count="exact")
        .eq("user_id", uid)
        .execute()
    )
    total_chunks = chunks_resp.count if chunks_resp.count is not None else len(chunks_resp.data or [])

    # Conversation / message stats + token usage + persisted latency from assistant metadata
    msgs_resp = (
        client.table("chat_messages")
        .select("role, conversation_id, sources, metadata")
        .eq("user_id", uid)
        .execute()
    )
    msg_rows = msgs_resp.data or []
    total_messages = len(msg_rows)
    conversation_ids = {r["conversation_id"] for r in msg_rows}
    total_conversations = len(conversation_ids)

    assistant_msgs = [r for r in msg_rows if r.get("role") == "assistant"]
    ai_requests = len(assistant_msgs)
    retrieval_hits = sum(1 for r in assistant_msgs if r.get("sources"))

    token_sum = 0
    has_tokens = False
    latencies: list[float] = []
    for r in assistant_msgs:
        meta = r.get("metadata") or {}
        if not isinstance(meta, dict):
            continue
        usage = meta.get("usage")
        if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
            token_sum += usage["total_tokens"]
            has_tokens = True
        lat = meta.get("latency_ms")
        if isinstance(lat, (int, float)):
            latencies.append(float(lat))

    live_stats = telemetry_collector.snapshot(uid)
    avg_latency_ms: float | None = (
        round(sum(latencies) / len(latencies), 2)
        if latencies
        else live_stats["average_latency_ms"]  # type: ignore[assignment]
    )
    error_rate: float | None = live_stats["error_rate"]  # type: ignore[assignment]

    # Approval stats
    approvals_resp = (
        client.table("approvals").select("status").eq("user_id", uid).execute()
    )
    approval_rows = approvals_resp.data or []
    pending_approvals = sum(1 for a in approval_rows if a.get("status") == "pending")

    # Feedback stats
    feedback_resp = (
        client.table("feedback").select("rating").eq("user_id", uid).execute()
    )
    feedback_rows = feedback_resp.data or []
    thumbs_up = sum(1 for f in feedback_rows if f.get("rating") == "up")
    thumbs_down = sum(1 for f in feedback_rows if f.get("rating") == "down")

    # Recent audit activity
    audit_resp = (
        client.table("audit_events")
        .select("id, event_type, description, created_at")
        .eq("user_id", uid)
        .order("created_at", desc=True)
        .limit(10)
        .execute()
    )
    recent_activity = [ActivityEvent(**row) for row in (audit_resp.data or [])]

    return MetricsResponse(
        documents=DocumentMetrics(
            total=total_docs,
            indexed=indexed_docs,
            failed=failed_docs,
            total_chunks=total_chunks,
        ),
        conversations=ConversationMetrics(
            total=total_conversations,
            total_messages=total_messages,
        ),
        approvals=ApprovalMetrics(
            pending=pending_approvals,
            total=len(approval_rows),
        ),
        feedback=FeedbackMetrics(
            thumbs_up=thumbs_up,
            thumbs_down=thumbs_down,
            total=len(feedback_rows),
        ),
        usage=UsageMetrics(
            ai_requests=ai_requests,
            retrieval_hits=retrieval_hits,
            total_tokens=token_sum if has_tokens else None,
            average_latency_ms=avg_latency_ms,
            error_rate=error_rate,
        ),
        recent_activity=recent_activity,
    )
