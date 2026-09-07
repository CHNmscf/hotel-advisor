import json
from datetime import datetime, timedelta

from src.core.settings import PROJECT_ROOT
from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.evidence_card import EvidenceCard
from src.reputation.dimension_scorer import ReputationEngine
from src.visual.style_classifier import classify_visual_style

NOW = datetime(2026, 8, 19, 12)
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"


def _card(case_index: int, score: float, days: int, item_index: int, *, dated: bool = True):
    return EvidenceCard(
        hotel_uid=f"hotel-{case_index}",
        hotel_name=f"人工样本酒店{case_index}",
        city="南昌",
        source_tier=SourceTier.MANUAL_VERIFICATION,
        source_platform="source_a" if item_index % 2 == 0 else "source_b",
        source_url=f"https://example.com/{case_index}/{days}/{item_index}",
        evidence_text="人工标注的酒店卫生趋势评审证据，包含明确时间和状态描述",
        dimension=[EvidenceDimension.HYGIENE],
        sentiment=EvidenceSentiment.POSITIVE if score > 0 else EvidenceSentiment.NEGATIVE,
        sentiment_score=score,
        severity=0.95 if score < 0 else 0.7,
        confidence=0.95,
        identity_confidence=1,
        anti_spam_score=1,
        event_time=NOW - timedelta(days=days) if dated else None,
        time_confidence=0.95 if dated else 0.2,
    )


def test_reputation_trend_label_accuracy_meets_phase_j_gate():
    cases = json.loads((FIXTURES / "phase_j_reputation_cases.json").read_text(encoding="utf-8"))
    correct = 0
    for case_index, case in enumerate(cases):
        cards = []
        cards.extend(
            _card(case_index, score, 10 + index, index)
            for index, score in enumerate(case.get("recent_scores", []))
        )
        cards.extend(
            _card(case_index, score, 90 + index, index)
            for index, score in enumerate(case.get("baseline_scores", []))
        )
        cards.extend(
            _card(case_index, score, 0, index, dated=False)
            for index, score in enumerate(case.get("unknown_scores", []))
        )
        snapshot = ReputationEngine().score_dimension(
            f"hotel-{case_index}", EvidenceDimension.HYGIENE, cards, now=NOW
        )
        correct += snapshot.trend.value == case["expected_trend"]
        assert ("critical_recent_issue" in snapshot.risk_flags) is case["critical"]
    assert correct / len(cases) >= 0.85


def test_visual_style_label_accuracy_meets_phase_j_gate():
    cases = json.loads((FIXTURES / "phase_j_visual_cases.json").read_text(encoding="utf-8"))
    predictions = [classify_visual_style(case["dimensions"], case["tags"]) for case in cases]
    correct = sum(prediction == case["expected"] for prediction, case in zip(predictions, cases))
    assert correct / len(cases) >= 0.80
