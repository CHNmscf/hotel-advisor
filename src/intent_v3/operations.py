"""Deterministic application of IntentDelta to EffectiveIntentV3."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from src.intent_v3.models import (
    COLLECTION_FIELDS,
    EffectiveIntentV3,
    IntentDelta,
    IntentKind,
    IntentOperation,
    IntentOperationType,
    IntentSource,
    RequirementStrength,
)


def _dedupe(values: list[Any]) -> list[Any]:
    output: list[Any] = []
    for value in values:
        if value not in output:
            output.append(value)
    return output


def _remove_candidate(
    candidates: list[IntentOperation], operation: IntentOperation
) -> list[IntentOperation]:
    return [
        item
        for item in candidates
        if not (item.field == operation.field and item.value == operation.value)
    ]


def _upsert_candidate(
    candidates: list[IntentOperation], operation: IntentOperation
) -> list[IntentOperation]:
    filtered = _remove_candidate(candidates, operation)
    filtered.append(operation)
    return filtered


def _remove_overridden(
    candidates: list[IntentOperation], operation: IntentOperation
) -> list[IntentOperation]:
    return [
        item
        for item in candidates
        if not (
            item.field == operation.field
            and item.value == operation.value
            and item.source is not IntentSource.CURRENT_USER_INPUT
        )
    ]


def _reset_session_state(state: EffectiveIntentV3) -> EffectiveIntentV3:
    keep_fields = {
        field
        for field, source in state.slot_sources.items()
        if source in {IntentSource.EXPLICIT_USER_PROFILE, IntentSource.SYSTEM_DEFAULT}
    }
    return state.model_copy(
        update={
            "intent_kind": IntentKind.RESET_CONTEXT,
            "slot_values": {key: state.slot_values[key] for key in keep_fields},
            "slot_sources": {key: state.slot_sources[key] for key in keep_fields},
            "slot_confidences": {key: state.slot_confidences[key] for key in keep_fields},
            "explicit_fields": [],
            "hard_requirement_candidates": [],
            "exclusion_candidates": [],
            "soft_preference_candidates": [
                item
                for item in state.soft_preference_candidates
                if item.source is IntentSource.EXPLICIT_USER_PROFILE
            ],
            "referenced_hotel_uid": None,
            "capability_requests": [],
            "state_version": state.state_version + 1,
        }
    )


def apply_delta(
    previous: EffectiveIntentV3 | None,
    delta: IntentDelta,
) -> EffectiveIntentV3:
    state = previous.model_copy(deep=True) if previous else EffectiveIntentV3()
    if delta.intent_kind is IntentKind.RESET_CONTEXT:
        return _reset_session_state(state)

    values = dict(state.slot_values)
    sources = {
        field: (
            IntentSource.SESSION_INTENT if source is IntentSource.CURRENT_USER_INPUT else source
        )
        for field, source in state.slot_sources.items()
    }
    confidences = dict(state.slot_confidences)
    explicit = list(state.explicit_fields)

    def inherited(items: list[IntentOperation]) -> list[IntentOperation]:
        return [
            item.model_copy(update={"source": IntentSource.SESSION_INTENT})
            if item.source is IntentSource.CURRENT_USER_INPUT
            else item
            for item in items
        ]

    hard = inherited(state.hard_requirement_candidates)
    excluded = inherited(state.exclusion_candidates)
    soft = inherited(state.soft_preference_candidates)

    for operation in delta.operations:
        field = operation.field
        if operation.op is IntentOperationType.UNSET:
            values.pop(field, None)
            sources.pop(field, None)
            confidences.pop(field, None)
            explicit = [item for item in explicit if item != field]
            hard = [item for item in hard if item.field != field]
            excluded = [item for item in excluded if item.field != field]
            soft = [item for item in soft if item.field != field]
            continue

        if operation.op is IntentOperationType.REMOVE:
            current = list(values.get(field, []))
            values[field] = [item for item in current if item != operation.value]
            hard = _remove_candidate(hard, operation)
            excluded = _remove_candidate(excluded, operation)
            soft = _remove_candidate(soft, operation)
            continue

        if field in COLLECTION_FIELDS:
            current = list(values.get(field, []))
            values[field] = _dedupe(current + [operation.value])
        else:
            values[field] = operation.value
        sources[field] = operation.source
        confidences[field] = operation.confidence
        if operation.explicit and field not in explicit:
            explicit.append(field)

        hard = _remove_overridden(hard, operation)
        excluded = _remove_overridden(excluded, operation)
        soft = _remove_overridden(soft, operation)
        if operation.strength is RequirementStrength.REQUIRED:
            hard = _upsert_candidate(hard, operation)
        elif operation.strength is RequirementStrength.EXCLUDED:
            excluded = _upsert_candidate(excluded, operation)
        else:
            soft = _upsert_candidate(soft, operation)

        if operation.op is IntentOperationType.REPLACE and field == "location":
            for dependent in ("location_preference", "excluded_hotel_uid"):
                values.pop(dependent, None)
                sources.pop(dependent, None)
                confidences.pop(dependent, None)
            hard = [item for item in hard if item.field not in {"location_preference", "hotel_uid"}]
            excluded = [
                item for item in excluded if item.field not in {"excluded_hotel_uid", "hotel_uid"}
            ]

    if any(item.field in {"budget_min", "budget_max"} for item in delta.operations):
        capability_requests = _dedupe(state.capability_requests + ["live_price"])
    else:
        capability_requests = list(state.capability_requests)

    if any(item.field in {"check_in", "nights"} for item in delta.operations):
        check_in = values.get("check_in")
        nights = values.get("nights")
        if check_in and nights:
            try:
                start = datetime.strptime(str(check_in), "%Y-%m-%d").date()
                values["check_out"] = (start + timedelta(days=int(nights))).isoformat()
                sources["check_out"] = sources.get("check_in", IntentSource.SESSION_INTENT)
                confidences["check_out"] = min(
                    confidences.get("check_in", 1.0), confidences.get("nights", 1.0)
                )
            except (TypeError, ValueError):
                values.pop("check_out", None)
                sources.pop("check_out", None)
                confidences.pop("check_out", None)

    return EffectiveIntentV3(
        intent_kind=delta.intent_kind,
        slot_values=values,
        slot_sources=sources,
        slot_confidences=confidences,
        explicit_fields=explicit,
        hard_requirement_candidates=hard,
        exclusion_candidates=excluded,
        soft_preference_candidates=soft,
        referenced_hotel_uid=delta.referenced_hotel_uid,
        capability_requests=capability_requests,
        intent_version=state.intent_version,
        state_version=state.state_version + 1,
    )
