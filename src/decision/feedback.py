"""匿名轻量反馈记录；不直接修改客观酒店质量。"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from src.core.settings import PROJECT_ROOT, get_settings
from src.core.types import FeedbackEventType


class RecommendationFeedback(BaseModel):
    feedback_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    decision_id: str
    event_type: FeedbackEventType
    note: str | None = Field(default=None, max_length=500)
    created_at: datetime = Field(default_factory=datetime.now)


class InformationReviewItem(BaseModel):
    review_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    feedback_id: str
    decision_id: str
    note: str | None = None
    status: str = "pending"
    created_at: datetime = Field(default_factory=datetime.now)


class InformationReviewQueue:
    def __init__(self, audit_path: str | Path | None = None) -> None:
        self._items: list[InformationReviewItem] = []
        self._audit_path = Path(audit_path) if audit_path else None
        self._lock = threading.RLock()

    def enqueue(self, feedback: RecommendationFeedback) -> InformationReviewItem:
        item = InformationReviewItem(
            feedback_id=feedback.feedback_id,
            decision_id=feedback.decision_id,
            note=feedback.note,
        )
        with self._lock:
            self._items.append(item)
            if self._audit_path:
                self._audit_path.parent.mkdir(parents=True, exist_ok=True)
                with self._audit_path.open("a", encoding="utf-8") as handle:
                    handle.write(item.model_dump_json() + "\n")
        return item

    def pending(self) -> list[InformationReviewItem]:
        return [item for item in self._items if item.status == "pending"]


class FeedbackRepository:
    def __init__(self, audit_path: str | Path | None = None) -> None:
        self._items: list[RecommendationFeedback] = []
        self._audit_path = Path(audit_path) if audit_path else None
        self._lock = threading.RLock()

    def save(self, feedback: RecommendationFeedback) -> None:
        with self._lock:
            self._items.append(feedback)
            if self._audit_path:
                self._audit_path.parent.mkdir(parents=True, exist_ok=True)
                with self._audit_path.open("a", encoding="utf-8") as handle:
                    handle.write(feedback.model_dump_json() + "\n")

    def for_decision(self, decision_id: str) -> list[RecommendationFeedback]:
        return [item for item in self._items if item.decision_id == decision_id]

    def load_jsonl(self) -> int:
        if not self._audit_path or not self._audit_path.exists():
            return 0
        count = 0
        for line in self._audit_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                self._items.append(RecommendationFeedback.model_validate(json.loads(line)))
                count += 1
        return count


_repository: FeedbackRepository | None = None
_review_queue: InformationReviewQueue | None = None


def get_feedback_repository() -> FeedbackRepository:
    global _repository
    if _repository is None:
        path = Path(get_settings().decision.feedback_audit_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _repository = FeedbackRepository(path)
        _repository.load_jsonl()
    return _repository


def get_information_review_queue() -> InformationReviewQueue:
    global _review_queue
    if _review_queue is None:
        path = Path(get_settings().decision.information_review_queue_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _review_queue = InformationReviewQueue(path)
    return _review_queue
