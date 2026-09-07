"""VisualAssessment 快照仓库，保留可重放 JSONL 历史。"""

from __future__ import annotations

import json
from pathlib import Path

from src.core.settings import PROJECT_ROOT, get_settings
from src.core.types import VisualAssessment


class VisualAssessmentRepository:
    def __init__(self, audit_path: str | Path | None = None) -> None:
        self._latest: dict[str, VisualAssessment] = {}
        self._history: list[VisualAssessment] = []
        self._audit_path = Path(audit_path) if audit_path else None

    def save(self, assessment: VisualAssessment) -> None:
        self._latest[assessment.hotel_uid] = assessment
        self._history.append(assessment)
        if self._audit_path:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_path.open("a", encoding="utf-8") as handle:
                handle.write(assessment.model_dump_json() + "\n")

    def get_latest(self, hotel_uid: str) -> VisualAssessment | None:
        return self._latest.get(hotel_uid)

    def history(self, hotel_uid: str) -> list[VisualAssessment]:
        return [item for item in self._history if item.hotel_uid == hotel_uid]

    def load_jsonl(self) -> int:
        if not self._audit_path or not self._audit_path.exists():
            return 0
        loaded = 0
        for line in self._audit_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            assessment = VisualAssessment.model_validate(json.loads(line))
            self._latest[assessment.hotel_uid] = assessment
            self._history.append(assessment)
            loaded += 1
        return loaded


_repository: VisualAssessmentRepository | None = None


def get_visual_repository() -> VisualAssessmentRepository:
    global _repository
    if _repository is None:
        path = Path(get_settings().visual_v2.assessment_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _repository = VisualAssessmentRepository(path)
        _repository.load_jsonl()
    return _repository
