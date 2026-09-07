"""推荐决策审计记录仓库。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from src.core.settings import PROJECT_ROOT, get_settings
from src.core.types import HotelQualitySnapshot, RecommendationDecision


class QualitySnapshotRepository:
    def __init__(self, audit_path: str | Path | None = None) -> None:
        self._items: dict[str, HotelQualitySnapshot] = {}
        self._latest: dict[str, HotelQualitySnapshot] = {}
        self._audit_path = Path(audit_path) if audit_path else None
        self._lock = threading.RLock()

    def save(self, snapshot: HotelQualitySnapshot) -> None:
        with self._lock:
            self._items[snapshot.snapshot_id] = snapshot
            self._latest[snapshot.hotel_uid] = snapshot
            if self._audit_path:
                self._audit_path.parent.mkdir(parents=True, exist_ok=True)
                with self._audit_path.open("a", encoding="utf-8") as handle:
                    handle.write(snapshot.model_dump_json() + "\n")

    def get(self, snapshot_id: str) -> HotelQualitySnapshot | None:
        return self._items.get(snapshot_id)

    def get_latest(self, hotel_uid: str) -> HotelQualitySnapshot | None:
        return self._latest.get(hotel_uid)

    def load_jsonl(self) -> int:
        if not self._audit_path or not self._audit_path.exists():
            return 0
        count = 0
        for line in self._audit_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = HotelQualitySnapshot.model_validate(json.loads(line))
            self._items[item.snapshot_id] = item
            self._latest[item.hotel_uid] = item
            count += 1
        return count


class DecisionRepository:
    def __init__(self, audit_path: str | Path | None = None) -> None:
        self._items: dict[str, RecommendationDecision] = {}
        self._audit_path = Path(audit_path) if audit_path else None
        self._lock = threading.RLock()

    def save_many(self, decisions: list[RecommendationDecision]) -> None:
        with self._lock:
            for decision in decisions:
                self._items[decision.decision_id] = decision
            if self._audit_path and decisions:
                self._audit_path.parent.mkdir(parents=True, exist_ok=True)
                with self._audit_path.open("a", encoding="utf-8") as handle:
                    for decision in decisions:
                        handle.write(decision.model_dump_json() + "\n")

    def get(self, decision_id: str) -> RecommendationDecision | None:
        return self._items.get(decision_id)

    def all(self) -> list[RecommendationDecision]:
        return list(self._items.values())

    def load_jsonl(self) -> int:
        if not self._audit_path or not self._audit_path.exists():
            return 0
        count = 0
        for line in self._audit_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = RecommendationDecision.model_validate(json.loads(line))
                self._items[item.decision_id] = item
                count += 1
        return count


_repository: DecisionRepository | None = None
_quality_repository: QualitySnapshotRepository | None = None


def get_decision_repository() -> DecisionRepository:
    global _repository
    if _repository is None:
        path = Path(get_settings().decision.decision_audit_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _repository = DecisionRepository(path)
        _repository.load_jsonl()
    return _repository


def get_quality_repository() -> QualitySnapshotRepository:
    global _quality_repository
    if _quality_repository is None:
        path = Path(get_settings().decision.quality_snapshot_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _quality_repository = QualitySnapshotRepository(path)
        _quality_repository.load_jsonl()
    return _quality_repository
