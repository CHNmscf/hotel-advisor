"""Thread-safe eligibility audit repository with optional JSONL mirror."""

from __future__ import annotations

import threading
from pathlib import Path

from src.constraints.models import EligibilityDecision


class EligibilityRepository:
    def __init__(self, audit_path: str | Path | None = None) -> None:
        self._items: dict[str, EligibilityDecision] = {}
        self._path = Path(audit_path) if audit_path else None
        self._lock = threading.RLock()

    def save_many(self, decisions: list[EligibilityDecision]) -> None:
        with self._lock:
            for decision in decisions:
                self._items[decision.decision_id] = decision
            if self._path and decisions:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as handle:
                    for decision in decisions:
                        handle.write(decision.model_dump_json() + "\n")

    def get(self, decision_id: str) -> EligibilityDecision | None:
        return self._items.get(decision_id)
