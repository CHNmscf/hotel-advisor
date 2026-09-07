"""Merge current search intent, explicit user profile, and defaults."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.api.schemas.user_schema import HotelUserProfile
from src.core.types import ParsedIntent, TravelScenario

CURRENT_QUERY = "current_query"
USER_PROFILE = "user_profile"
DEFAULT = "default"

MERGE_FIELDS = (
    "location",
    "check_in",
    "check_out",
    "budget_min",
    "budget_max",
    "style_preference",
    "brand_preference",
    "scenario",
    "location_preference",
    "facility_preference",
    "ota_preference",
    "negative_preference",
)


@dataclass(frozen=True)
class ProfileMergeResult:
    merged_intent: ParsedIntent
    merge_sources: dict[str, str]
    profile_used: bool


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if value == "":
        return False
    if value == []:
        return False
    if isinstance(value, TravelScenario) and value == TravelScenario.UNKNOWN:
        return False
    return True


def _normalize_field_value(field: str, value: Any) -> Any:
    if field == "scenario" and isinstance(value, str):
        try:
            return TravelScenario(value)
        except ValueError:
            return TravelScenario.UNKNOWN
    return value


class ProfileMergeService:
    """Apply current_query > explicit_user_profile > default by field."""

    def merge(
        self,
        current_intent: ParsedIntent,
        user_preferences: HotelUserProfile | None,
        default_values: dict[str, Any] | None = None,
    ) -> ProfileMergeResult:
        defaults = default_values or {}
        profile_data = user_preferences.model_dump() if user_preferences else {}
        current_data = current_intent.model_dump()

        updates: dict[str, Any] = {}
        merge_sources: dict[str, str] = {}
        profile_used = False

        for field in MERGE_FIELDS:
            current_value = current_data.get(field)
            profile_value = profile_data.get(field)
            default_value = defaults.get(field)

            if _has_value(current_value):
                updates[field] = _normalize_field_value(field, current_value)
                merge_sources[field] = CURRENT_QUERY
            elif _has_value(profile_value):
                updates[field] = _normalize_field_value(field, profile_value)
                merge_sources[field] = USER_PROFILE
                profile_used = True
            elif _has_value(default_value):
                updates[field] = _normalize_field_value(field, default_value)
                merge_sources[field] = DEFAULT

        merged = current_intent.model_copy(update=updates).with_core_defaults()
        return ProfileMergeResult(
            merged_intent=merged,
            merge_sources=merge_sources,
            profile_used=profile_used,
        )
