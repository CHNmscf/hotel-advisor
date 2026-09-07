"""推荐轻量反馈 API。反馈只用于评估和校准，不直接改酒店质量分。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.core.session import get_or_create_session_id
from src.core.types import FeedbackEventType
from src.decision.feedback import (
    RecommendationFeedback,
    get_feedback_repository,
    get_information_review_queue,
)
from src.decision.repository import get_decision_repository

router = APIRouter()


class FeedbackRequest(BaseModel):
    event_type: FeedbackEventType
    note: str | None = Field(default=None, max_length=500)


@router.post("/recommendations/{decision_id}/feedback")
async def submit_recommendation_feedback(
    decision_id: str,
    request: FeedbackRequest,
    session_id: str = Depends(get_or_create_session_id),
) -> dict:
    decision = get_decision_repository().get(decision_id)
    if not decision or (decision.session_id and decision.session_id != session_id):
        raise HTTPException(status_code=404, detail="Recommendation decision not found")
    feedback = RecommendationFeedback(
        decision_id=decision_id,
        event_type=request.event_type,
        note=request.note,
    )
    get_feedback_repository().save(feedback)
    review_id = None
    if request.event_type is FeedbackEventType.INFORMATION_INCORRECT:
        review_id = get_information_review_queue().enqueue(feedback).review_id
    return {
        "success": True,
        "feedback_id": feedback.feedback_id,
        "message": "反馈已记录；客观酒店质量分不会被该事件直接修改。",
        "review_id": review_id,
    }
