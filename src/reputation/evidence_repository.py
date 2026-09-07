"""动态口碑重算所需的证据历史；按内容和来源幂等保存。"""

from __future__ import annotations

from pathlib import Path

from src.core.settings import PROJECT_ROOT, get_settings
from src.pipeline.evidence_card import EvidenceCard


class EvidenceHistoryRepository:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._items: dict[tuple[str, str, str], EvidenceCard] = {}

    @staticmethod
    def _key(card: EvidenceCard) -> tuple[str, str, str]:
        digest = card.canonical_hash or card.evidence_id
        return card.hotel_uid, card.source_url, digest

    def save_many(self, cards: list[EvidenceCard]) -> int:
        new_cards: list[EvidenceCard] = []
        for card in cards:
            key = self._key(card)
            if key not in self._items:
                new_cards.append(card)
            self._items[key] = card
        if self.path and new_cards:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                for card in new_cards:
                    handle.write(card.model_dump_json() + "\n")
        return len(new_cards)

    def for_hotel(self, hotel_uid: str) -> list[EvidenceCard]:
        return [card for card in self._items.values() if card.hotel_uid == hotel_uid]

    def load_jsonl(self) -> int:
        if not self.path or not self.path.exists():
            return 0
        loaded = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                card = EvidenceCard.model_validate_json(line)
                self._items[self._key(card)] = card
                loaded += 1
        return loaded


_repository: EvidenceHistoryRepository | None = None


def get_evidence_history_repository() -> EvidenceHistoryRepository:
    global _repository
    if _repository is None:
        path = Path(get_settings().reputation.evidence_history_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        _repository = EvidenceHistoryRepository(path)
        _repository.load_jsonl()
    return _repository
