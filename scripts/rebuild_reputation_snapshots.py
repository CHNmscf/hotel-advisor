"""从 EvidenceCard JSONL 重建动态口碑快照。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.pipeline.evidence_card import EvidenceCard
from src.reputation.dimension_scorer import ReputationEngine
from src.reputation.snapshot_repository import get_reputation_repository


def main(args: argparse.Namespace) -> None:
    cards_by_hotel: dict[str, list[EvidenceCard]] = defaultdict(list)
    for line in Path(args.input).read_text(encoding="utf-8").splitlines():
        if line.strip():
            card = EvidenceCard.model_validate_json(line)
            cards_by_hotel[card.hotel_uid].append(card)

    repository = get_reputation_repository()
    engine = ReputationEngine()
    snapshot_time = datetime.fromisoformat(args.snapshot_at) if args.snapshot_at else None
    for hotel_uid, cards in cards_by_hotel.items():
        snapshot = engine.build_snapshot(
            hotel_uid,
            cards,
            now=snapshot_time,
            previous=repository.get_latest(hotel_uid),
        )
        repository.save(snapshot)
    print(
        json.dumps(
            {"hotels": len(cards_by_hotel), "evidence": sum(map(len, cards_by_hotel.values()))}
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="重建动态酒店口碑快照")
    parser.add_argument("--input", required=True, help="EvidenceCard JSONL")
    parser.add_argument("--snapshot-at", help="ISO 格式快照时间")
    main(parser.parse_args())
