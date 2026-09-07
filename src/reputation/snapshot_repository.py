"""动态信誉快照仓库；默认内存，可选 JSONL 审计持久化。"""

from __future__ import annotations

import json
from pathlib import Path

from src.core.settings import PROJECT_ROOT, get_settings
from src.core.types import HotelReputationSnapshot


class ReputationSnapshotRepository:
    def __init__(self, audit_path: str | Path | None = None) -> None:
        self._latest: dict[str, HotelReputationSnapshot] = {}
        self._history: list[HotelReputationSnapshot] = []
        self._audit_path = Path(audit_path) if audit_path else None

    def save(self, snapshot: HotelReputationSnapshot) -> None:
        self._latest[snapshot.hotel_uid] = snapshot
        self._history.append(snapshot)
        if self._audit_path:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_path.open("a", encoding="utf-8") as handle:
                handle.write(snapshot.model_dump_json() + "\n")

    def get_latest(self, hotel_uid: str) -> HotelReputationSnapshot | None:
        return self._latest.get(hotel_uid)

    def history(self, hotel_uid: str) -> list[HotelReputationSnapshot]:
        return [item for item in self._history if item.hotel_uid == hotel_uid]

    def load_jsonl(self) -> int:
        if not self._audit_path or not self._audit_path.exists():
            return 0
        loaded = 0
        for line in self._audit_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            snapshot = HotelReputationSnapshot.model_validate(json.loads(line))
            self._latest[snapshot.hotel_uid] = snapshot
            self._history.append(snapshot)
            loaded += 1
        return loaded


_repository: ReputationSnapshotRepository | None = None


def get_reputation_repository() -> ReputationSnapshotRepository:
    global _repository
    if _repository is None:
        path = Path(get_settings().reputation.snapshot_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _repository = ReputationSnapshotRepository(path)
        _repository.load_jsonl()
    return _repository
