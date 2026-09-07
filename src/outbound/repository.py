"""外部平台链接的版本化 JSONL 状态仓库。"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from src.core.settings import PROJECT_ROOT, get_settings
from src.core.types import OutboundLink


class OutboundLinkRecord(BaseModel):
    hotel_uid: str
    link: OutboundLink
    consecutive_failures: int = Field(default=0, ge=0)
    last_checked_at: datetime | None = None


class OutboundLinkRepository:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._latest: dict[tuple[str, str, str], OutboundLinkRecord] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _key(record: OutboundLinkRecord) -> tuple[str, str, str]:
        return record.hotel_uid, record.link.platform.value, record.link.url

    def save(self, record: OutboundLinkRecord) -> None:
        with self._lock:
            key = self._key(record)
            if self._latest.get(key) == record:
                return
            self._latest[key] = record
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(record.model_dump_json() + "\n")

    def save_links(self, hotel_uid: str, links: list[OutboundLink]) -> None:
        for link in links:
            key = (hotel_uid, link.platform.value, link.url)
            existing = self._latest.get(key)
            if existing:
                self.save(
                    existing.model_copy(
                        update={"link": link.model_copy(update={"status": existing.link.status})}
                    )
                )
            else:
                self.save(OutboundLinkRecord(hotel_uid=hotel_uid, link=link))

    def records(self) -> list[OutboundLinkRecord]:
        return list(self._latest.values())

    def active_for_hotel(self, hotel_uid: str) -> list[OutboundLink]:
        return [
            item.link
            for item in self._latest.values()
            if item.hotel_uid == hotel_uid and item.link.status == "active"
        ]

    def has_records_for_hotel(self, hotel_uid: str) -> bool:
        return any(item.hotel_uid == hotel_uid for item in self._latest.values())

    def load_jsonl(self) -> int:
        if not self.path or not self.path.exists():
            return 0
        count = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = OutboundLinkRecord.model_validate(json.loads(line))
                self._latest[self._key(record)] = record
                count += 1
        return count


_repository: OutboundLinkRepository | None = None


def get_outbound_repository() -> OutboundLinkRepository:
    global _repository
    if _repository is None:
        path = Path(get_settings().release_scope.outbound_links_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _repository = OutboundLinkRepository(path)
        _repository.load_jsonl()
    return _repository
