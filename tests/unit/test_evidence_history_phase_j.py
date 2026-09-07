from pathlib import Path

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.evidence_card import EvidenceCard
from src.reputation.evidence_repository import EvidenceHistoryRepository


def make_card(evidence_id: str, text: str) -> EvidenceCard:
    card = EvidenceCard(
        evidence_id=evidence_id,
        hotel_uid="h1",
        hotel_name="南昌测试酒店",
        city="南昌",
        source_tier=SourceTier.SEARCH_API,
        source_platform="ctrip",
        source_url="https://example.com/hotel/1",
        evidence_text=text,
        dimension=[EvidenceDimension.HYGIENE],
        sentiment=EvidenceSentiment.POSITIVE,
    )
    card.compute_hashes()
    return card


def test_evidence_history_is_idempotent_and_reloadable(tmp_path: Path):
    path = tmp_path / "history.jsonl"
    repository = EvidenceHistoryRepository(path)
    first = make_card("ev-1", "房间床品干净整洁，卫浴表面维护状态良好")
    duplicate = make_card("ev-2", "房间床品干净整洁，卫浴表面维护状态良好")
    second = make_card("ev-3", "近期复住仍然保持干净，清洁细节稳定")
    assert repository.save_many([first, duplicate, second]) == 2
    assert len(repository.for_hotel("h1")) == 2

    restored = EvidenceHistoryRepository(path)
    assert restored.load_jsonl() == 2
    assert {item.evidence_id for item in restored.for_hotel("h1")} == {"ev-1", "ev-3"}
