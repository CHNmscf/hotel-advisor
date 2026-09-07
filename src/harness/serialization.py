"""Rehydrate known graph-node checkpoint payloads after process restart."""

from __future__ import annotations

from typing import Any

from src.constraints.models import ConstraintCompilation, EligibilityDecision
from src.core.types import (
    ClarifyQuestion,
    Hotel,
    HotelReputationSnapshot,
    ParsedIntent,
    Recommendation,
    Score,
    VisualAssessment,
)
from src.intent_v3.models import EffectiveIntentV3, IntentDelta
from src.security.models import RequestSecurityContext


def _one(output: dict[str, Any], key: str, model) -> None:
    value = output.get(key)
    if isinstance(value, dict):
        output[key] = model.model_validate(value)


def _list(output: dict[str, Any], key: str, model) -> None:
    value = output.get(key)
    if isinstance(value, list):
        output[key] = [
            model.model_validate(item) if isinstance(item, dict) else item for item in value
        ]


def _mapping(output: dict[str, Any], key: str, model) -> None:
    value = output.get(key)
    if isinstance(value, dict):
        output[key] = {
            item_key: model.model_validate(item) if isinstance(item, dict) else item
            for item_key, item in value.items()
        }


def rehydrate_node_output(node_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    output = dict(payload)
    _one(output, "security_context", RequestSecurityContext)
    _one(output, "parsed_intent", ParsedIntent)
    _one(output, "previous_parsed_intent", ParsedIntent)
    _one(output, "clarify_question", ClarifyQuestion)
    _one(output, "intent_delta", IntentDelta)
    _one(output, "effective_intent_v3", EffectiveIntentV3)
    _one(output, "constraint_compilation", ConstraintCompilation)
    for key in ("candidates", "eligible_candidates", "unverified_candidates"):
        _list(output, key, Hotel)
    _mapping(output, "reputation_snapshots", HotelReputationSnapshot)
    _mapping(output, "visual_assessments", VisualAssessment)
    _mapping(output, "eligibility_decisions", EligibilityDecision)
    _list(output, "recommendations", Recommendation)
    _list(output, "scores", Score)
    return output
