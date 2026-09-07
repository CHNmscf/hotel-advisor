"""Semantic guard for model-produced IntentDelta."""

from __future__ import annotations

from src.intent_v3.models import IntentDelta, IntentSource, RequirementStrength


def validate_intent_delta(
    delta: IntentDelta,
    *,
    max_operations: int,
    current_session_hotel_uids: set[str] | None = None,
) -> IntentDelta:
    if len(delta.operations) > max_operations:
        raise ValueError("too_many_operations")
    allowed_hotel_uids = current_session_hotel_uids or set()
    if delta.referenced_hotel_uid and delta.referenced_hotel_uid not in allowed_hotel_uids:
        raise ValueError("cross_session_reference")
    for operation in delta.operations:
        if operation.source is IntentSource.EXPLICIT_USER_PROFILE and operation.strength in {
            RequirementStrength.REQUIRED,
            RequirementStrength.EXCLUDED,
        }:
            raise ValueError("profile_hard_constraint_escalation")
        if operation.field in {"hotel_uid", "excluded_hotel_uid"}:
            values = operation.value if isinstance(operation.value, list) else [operation.value]
            if any(value not in allowed_hotel_uids for value in values):
                raise ValueError("cross_session_reference")
    return delta
