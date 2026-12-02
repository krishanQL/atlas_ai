"""
ATLAS Enterprise AI — Feedback routes
POST /api/feedback
"""

from __future__ import annotations

import uuid
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.auth import CurrentUser
from app.db import get_supabase_service_client
from app.observability import get_logger

router = APIRouter(prefix="/api/feedback", tags=["feedback"])
logger = get_logger(__name__)


class FeedbackRequest(BaseModel):
    message_id: UUID
    rating: Literal["up", "down"]
    comment: str | None = Field(None, max_length=1000)


class FeedbackResponse(BaseModel):
    feedback_id: str
    message: str


@router.post("", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
async def submit_feedback(payload: FeedbackRequest, user: CurrentUser):
    client = get_supabase_service_client()
    feedback_id = str(uuid.uuid4())
    client.table("feedback").insert(
        {
            "id": feedback_id,
            "user_id": user["id"],
            "message_id": str(payload.message_id),
            "rating": payload.rating,
            "comment": payload.comment,
        }
    ).execute()
    logger.info(
        "feedback_submitted",
        feedback_id=feedback_id,
        rating=payload.rating,
        user_id=user["id"],
    )
    return FeedbackResponse(feedback_id=feedback_id, message="Feedback recorded.")
