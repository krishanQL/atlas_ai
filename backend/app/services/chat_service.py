"""
ATLAS Enterprise AI — Chat Service
Separates conversation orchestration and history management from FastAPI routes.
"""

from __future__ import annotations

import time
import uuid

from fastapi import HTTPException, status

from app.db import get_supabase_service_client
from app.graph import get_compiled_graph
from app.observability import get_logger, new_trace, telemetry_collector, tracer
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationSummary,
    MessageRecord,
    SourceCitation,
)

logger = get_logger(__name__)


async def run_chat_turn(payload: ChatRequest, user_id: str) -> ChatResponse:
    trace_id = new_trace()
    conversation_id = payload.conversation_id or str(uuid.uuid4())
    start = time.perf_counter()

    logger.info(
        "chat_request",
        trace_id=trace_id,
        user_id=user_id,
        conversation_id=conversation_id,
    )

    graph = get_compiled_graph()
    initial_state = {
        "user_id": user_id,
        "conversation_id": conversation_id,
        "question": payload.question,
        "document_ids": payload.document_ids,
        "validated_question": "",
        "history": [],
        "intent": "document_qa",
        "search_query": payload.question,
        "retrieved_chunks": [],
        "sources": [],
        "raw_answer": "",
        "grounded": False,
        "usage": None,
        "rag_result": None,
        "requires_approval": False,
        "action_type": None,
        "action_payload": None,
        "approval_id": None,
        "approval_reason": None,
        "assistant_message_id": None,
        "final_answer": "",
        "error": None,
        "started_at": start,
    }

    success = False
    try:
        with tracer().trace("chat.turn", user_id=user_id, conversation_id=conversation_id) as span:
            result = await graph.ainvoke(initial_state)

            if result.get("error") and not result.get("final_answer"):
                span.set_attribute("error", result["error"])
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=result["error"],
                )

            success = True
            sources = [SourceCitation(**s) for s in result.get("sources", [])]
            rag_meta = result.get("rag_result") or {}
            span.set_attribute("retrieved_count", rag_meta.get("retrieved_count", len(sources)))
            span.set_attribute("requires_approval", bool(result.get("requires_approval", False)))

            return ChatResponse(
                conversation_id=conversation_id,
                message_id=result.get("assistant_message_id"),
                answer=result.get("final_answer", ""),
                sources=sources,
                retrieved_count=rag_meta.get("retrieved_count", len(sources)),
                grounded=bool(rag_meta.get("grounded", result.get("grounded", False))),
                requires_approval=bool(result.get("requires_approval", False)),
                approval_id=result.get("approval_id"),
            )
    finally:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        telemetry_collector.record_request(user_id=user_id, latency_ms=latency_ms, success=success)


def get_user_conversations(user_id: str, limit: int = 20) -> list[ConversationSummary]:
    client = get_supabase_service_client()
    response = (
        client.table("chat_messages")
        .select("conversation_id, content, created_at")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .limit(limit * 20)
        .execute()
    )
    grouped: dict[str, dict] = {}
    for row in response.data or []:
        cid = row["conversation_id"]
        if cid not in grouped:
            grouped[cid] = {
                "last_message": row["content"][:100],
                "message_count": 1,
                "created_at": row["created_at"],
                "updated_at": row["created_at"],
            }
        else:
            grouped[cid]["message_count"] += 1
            grouped[cid]["created_at"] = row["created_at"]

    return [
        ConversationSummary(
            conversation_id=cid,
            last_message=data["last_message"],
            message_count=data["message_count"],
            created_at=data["created_at"],
            updated_at=data["updated_at"],
        )
        for cid, data in list(grouped.items())[:limit]
    ]


def get_conversation_history(
    user_id: str, conversation_id: str, limit: int = 50
) -> list[MessageRecord]:
    client = get_supabase_service_client()
    response = (
        client.table("chat_messages")
        .select("*")
        .eq("user_id", user_id)
        .eq("conversation_id", conversation_id)
        .order("created_at")
        .limit(limit)
        .execute()
    )
    return [MessageRecord(**row) for row in (response.data or [])]


def remove_conversation(user_id: str, conversation_id: str) -> None:
    client = get_supabase_service_client()
    client.table("chat_messages").delete().eq("conversation_id", conversation_id).eq(
        "user_id", user_id
    ).execute()
    logger.info(
        "conversation_deleted",
        conversation_id=conversation_id,
        user_id=user_id,
    )
