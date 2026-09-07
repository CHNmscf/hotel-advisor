"""Resolve constraint facts from catalog entities and Phase J snapshots."""

from __future__ import annotations

from datetime import UTC, datetime

from src.constraints.models import Constraint, ConstraintFact
from src.core.types import Hotel, HotelReputationSnapshot, VisualAssessment


def _now() -> datetime:
    return datetime.now(UTC)


class ConstraintFactResolver:
    def resolve(
        self,
        hotel: Hotel,
        constraint: Constraint,
        *,
        reputation: HotelReputationSnapshot | None = None,
        visual: VisualAssessment | None = None,
    ) -> ConstraintFact:
        fact_type = constraint.fact_type
        if fact_type == "hotel_uid":
            return self._known(hotel, fact_type, hotel.id, "catalog", hotel.id)
        if fact_type == "brand":
            aliases = {"亚朵": "atour", "全季": "ji_hotel", "希尔顿": "hilton"}
            return (
                self._known(
                    hotel,
                    fact_type,
                    aliases.get(hotel.brand, hotel.brand.lower()),
                    "catalog",
                    hotel.id,
                )
                if hotel.brand
                else self._unknown(hotel, fact_type)
            )
        if fact_type == "star":
            return (
                self._known(hotel, fact_type, hotel.star, "catalog", hotel.id)
                if hotel.star is not None
                else self._unknown(hotel, fact_type)
            )
        if fact_type == "hotel_type":
            return self._hotel_type(hotel)
        if fact_type == "facility":
            return self._facility(hotel, str(constraint.expected))
        if fact_type in {"quiet", "hygiene"}:
            return self._reputation_dimension(hotel, fact_type, reputation)
        if fact_type == "visual_style":
            if visual and visual.style_classification != "uncertain":
                return self._known(
                    hotel,
                    fact_type,
                    visual.style_classification,
                    "visual",
                    visual.assessment_id,
                    confidence=visual.visual_confidence,
                    observed_at=visual.assessed_at,
                )
            return self._unknown(hotel, fact_type)
        if fact_type == "renovation_recency":
            return self._renovation(hotel, visual)
        return self._unknown(hotel, fact_type)

    def _hotel_type(self, hotel: Hotel) -> ConstraintFact:
        text = " ".join([hotel.name, hotel.address, *hotel.tags]).lower()
        if any(item in text for item in ("钟点", "小时房", "休息房")):
            value = "hourly_room"
        elif any(item in text for item in ("公寓", "民宿")):
            value = "apartment"
        elif "酒店" in text or "hotel" in text:
            value = "hotel"
        else:
            return self._unknown(hotel, "hotel_type")
        return self._known(hotel, "hotel_type", value, "catalog", hotel.id)

    def _facility(self, hotel: Hotel, expected: str) -> ConstraintFact:
        aliases = {
            "elevator": ("电梯", "有电梯"),
            "breakfast": ("早餐", "含早"),
            "parking": ("停车", "停车场"),
        }
        negatives = {
            "elevator": ("无电梯", "没有电梯"),
            "breakfast": ("无早餐", "不含早"),
            "parking": ("无停车", "没有停车场"),
        }
        text = " ".join(hotel.tags).lower()
        if any(alias in text for alias in negatives.get(expected, ())):
            return self._known(hotel, "facility", [], "catalog", hotel.id)
        if any(alias in text for alias in aliases.get(expected, (expected,))):
            return self._known(hotel, "facility", [expected], "catalog", hotel.id)
        return self._unknown(hotel, "facility")

    def _reputation_dimension(
        self,
        hotel: Hotel,
        fact_type: str,
        reputation: HotelReputationSnapshot | None,
    ) -> ConstraintFact:
        key = "noise" if fact_type == "quiet" else "hygiene"
        dimension = reputation.dimension_scores.get(key) if reputation else None
        if not dimension or dimension.score is None or dimension.confidence < 0.3:
            return self._unknown(hotel, fact_type)
        return self._known(
            hotel,
            fact_type,
            dimension.score >= 60,
            "reputation",
            dimension.snapshot_id,
            confidence=dimension.confidence,
            observed_at=dimension.snapshot_at,
        )

    def _renovation(self, hotel: Hotel, visual: VisualAssessment | None) -> ConstraintFact:
        text = " ".join(hotel.tags)
        if "新装修" in text:
            return self._known(hotel, "renovation_recency", "recent", "catalog", hotel.id)
        if not visual:
            return self._unknown(hotel, "renovation_recency")
        supported = " ".join(visual.supported_claims)
        contradicted = " ".join(visual.contradicted_claims)
        if "新装修" in supported or "近期装修" in supported:
            return self._known(
                hotel,
                "renovation_recency",
                "recent",
                "visual",
                visual.assessment_id,
                confidence=visual.visual_confidence,
                observed_at=visual.assessed_at,
            )
        if "新装修" in contradicted or "老旧" in supported:
            return self._known(
                hotel,
                "renovation_recency",
                "not_recent",
                "visual",
                visual.assessment_id,
                confidence=visual.visual_confidence,
                observed_at=visual.assessed_at,
            )
        # Modern visual style alone is deliberately not evidence of recent renovation.
        return self._unknown(hotel, "renovation_recency")

    @staticmethod
    def _known(
        hotel: Hotel,
        fact_type: str,
        value,
        source_type: str,
        source_ref: str,
        *,
        confidence: float = 1.0,
        observed_at: datetime | None = None,
    ) -> ConstraintFact:
        return ConstraintFact(
            hotel_uid=hotel.id,
            fact_type=fact_type,
            value=value,
            confidence=confidence,
            status="known",
            source_type=source_type,
            source_ref=source_ref,
            observed_at=observed_at or _now(),
        )

    @staticmethod
    def _unknown(hotel: Hotel, fact_type: str) -> ConstraintFact:
        return ConstraintFact(hotel_uid=hotel.id, fact_type=fact_type)
