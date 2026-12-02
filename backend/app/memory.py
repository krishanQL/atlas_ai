"""
ATLAS Enterprise AI — Conversation Memory
Loads bounded recent chat turns with strict user isolation and persists messages.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.config import get_settings
from app.db import get_supabase_service_client
from app.observability import get_logger

logger = get_logger(__name__)

_ALLOWED_HISTORY_ROLES = {"user", "assistant"}
_MAX_TURN_CHARS = 4000


def load_conversation_history(
    conversation_id: str,
    user_id: str,
    window: int | None = None,
) -> list[dict[str, str]]:
    """
    Return the last `window` turns (up to `settings.memory_window`) for the conversation.
    Enforces user ownership (`user_id` filter) and returns messages in chronological order.
    """
    settings = get_settings()
    effective_window = max(1, min(window or settings.memory_window, settings.memory_window))
    client = get_supabase_service_client()

    response = (
        client.table("chat_messages")
        .select("role, content")
        .eq("conversation_id", conversation_id)
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .limit(effective_window)
        .execute()
    )

    raw_rows = list(reversed(response.data or []))
    messages: list[dict[str, str]] = []
    for row in raw_rows:
        role = str(row.get("role", ""))
        content = str(row.get("content", ""))
        if role not in _ALLOWED_HISTORY_ROLES or not content.strip():
            continue
        messages.append(
            {
                "role": role,
                "content": content[:_MAX_TURN_CHARS],
            }
        )

    logger.debug(
        "memory_loaded",
        conversation_id=conversation_id,
        user_id=user_id,
        turns=len(messages),
        window=effective_window,
    )
    return messages


def save_message(
    conversation_id: str,
    user_id: str,
    role: str,
    content: str,
    sources: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Persist a single chat message. Returns the new message id."""
    client = get_supabase_service_client()
    msg_id = str(uuid.uuid4())
    record = {
        "id": msg_id,
        "user_id": user_id,
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "sources": sources or [],
        "metadata": metadata or {},
    }
    response = client.table("chat_messages").insert(record).execute()
    saved_id: str = response.data[0]["id"] if response.data else msg_id
    logger.debug(
        "message_saved",
        conversation_id=conversation_id,
        role=role,
        message_id=saved_id,
    )
    return saved_id


def save_conversation_turn(
    conversation_id: str,
    user_id: str,
    user_content: str,
    assistant_content: str,
    sources: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Persist a user+assistant turn pair and return (user_msg_id, assistant_msg_id)."""
    user_msg_id = save_message(
        conversation_id=conversation_id,
        user_id=user_id,
        role="user",
        content=user_content,
    )
    assistant_msg_id = save_message(
        conversation_id=conversation_id,
        user_id=user_id,
        role="assistant",
        content=assistant_content,
        sources=sources or [],
        metadata=metadata or {},
    )
    return user_msg_id, assistant_msg_id
