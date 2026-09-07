"""Compatibility adapter between EffectiveIntentV3 and ParsedIntent V2."""

from __future__ import annotations

from src.core.types import ParsedIntent, TravelScenario
from src.intent_v3.models import EffectiveIntentV3


def to_parsed_intent(
    intent: EffectiveIntentV3, fallback: ParsedIntent | None = None
) -> ParsedIntent:
    values = dict(intent.slot_values)
    base = fallback.model_dump() if fallback else {}
    scenario = values.get("scenario", base.get("scenario", TravelScenario.UNKNOWN))
    try:
        scenario = TravelScenario(scenario)
    except ValueError:
        scenario = TravelScenario.UNKNOWN
    update = {
        key: values.get(key, base.get(key))
        for key in (
            "location",
            "check_in",
            "check_out",
            "nights",
            "budget_min",
            "budget_max",
            "guests",
            "room_count",
            "style_preference",
        )
    }
    update["scenario"] = scenario
    update["brand_preference"] = list(values.get("brand", base.get("brand_preference", [])))
    update["facility_preference"] = list(
        values.get("facility", base.get("facility_preference", []))
    )
    update["location_preference"] = list(
        values.get("location_preference", base.get("location_preference", []))
    )
    update["ota_preference"] = list(values.get("ota_preference", base.get("ota_preference", [])))
    update["intent_kind"] = intent.intent_kind.value
    update["parse_source"] = "intent_v3"
    return ParsedIntent(**update).with_core_defaults()
