"""
ATLAS Enterprise AI — Chat routes
POST   /api/chat
GET    /api/chat/history
GET    /api/chat/conversations
DELETE /api/chat/conversations/{conversation_id}
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.auth import CurrentUser
from app.rate_limit import enforce_rate_limit
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationSummary,
    MessageRecord,
)
from app.services.chat_service import (
    get_conversation_history,
    get_user_conversations,
    remove_conversation,
    run_chat_turn,
)

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("", response_model=ChatResponse, dependencies=[Depends(enforce_rate_limit)])
async def chat(payload: ChatRequest, user: CurrentUser):
    return await run_chat_turn(payload, user_id=user["id"])


@router.get("/conversations", response_model=list[ConversationSummary])
async def list_conversations(user: CurrentUser, limit: int = Query(20, ge=1, le=100)):
    return get_user_conversations(user_id=user["id"], limit=limit)


@router.get("/history", response_model=list[MessageRecord])
async def get_history(
    user: CurrentUser,
    conversation_id: UUID = Query(...),
    limit: int = Query(50, ge=1, le=200),
):
    return get_conversation_history(
        user_id=user["id"],
        conversation_id=str(conversation_id),
        limit=limit,
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: UUID, user: CurrentUser):
    remove_conversation(user_id=user["id"], conversation_id=str(conversation_id))
