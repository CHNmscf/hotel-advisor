"""Typed contracts for incremental, auditable intent state."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class IntentKind(StrEnum):
    HOTEL_DISCOVERY = "hotel_discovery"
    REFINE_SEARCH = "refine_search"
    HOTEL_DETAIL = "hotel_detail"
    RECOMMENDATION_EXPLAIN = "recommendation_explain"
    OUTBOUND_REQUEST = "outbound_request"
    FEEDBACK = "feedback"
    RESET_CONTEXT = "reset_context"
    UNSUPPORTED = "unsupported"


class IntentOperationType(StrEnum):
    SET = "set"
    UNSET = "unset"
    ADD = "add"
    REMOVE = "remove"
    REPLACE = "replace"


class RequirementStrength(StrEnum):
    REQUIRED = "required"
    EXCLUDED = "excluded"
    PREFERRED = "preferred"


class IntentSource(StrEnum):
    CURRENT_USER_INPUT = "current_user_input"
    SESSION_INTENT = "session_intent"
    EXPLICIT_USER_PROFILE = "explicit_user_profile"
    SYSTEM_DEFAULT = "system_default"
    RULE = "rule"
    LLM = "llm"


ALLOWED_INTENT_FIELDS = {
    "location",
    "check_in",
    "check_out",
    "nights",
    "budget_min",
    "budget_max",
    "guests",
    "room_count",
    "scenario",
    "style_preference",
    "brand",
    "facility",
    "hotel_type",
    "hotel_uid",
    "quiet",
    "hygiene",
    "visual_style",
    "renovation_recency",
    "location_preference",
    "ota_preference",
    "excluded_hotel_uid",
}

COLLECTION_FIELDS = {
    "brand",
    "facility",
    "hotel_type",
    "location_preference",
    "ota_preference",
    "excluded_hotel_uid",
}


class IntentOperation(BaseModel):
    op: IntentOperationType
    field: str
    value: Any = None
    strength: RequirementStrength = RequirementStrength.PREFERRED
    confidence: float = Field(default=1.0, ge=0, le=1)
    source: IntentSource = IntentSource.CURRENT_USER_INPUT
    evidence_span: str | None = Field(default=None, max_length=200)
    explicit: bool = True

    @model_validator(mode="after")
    def validate_semantics(self) -> IntentOperation:
        if self.field not in ALLOWED_INTENT_FIELDS:
            raise ValueError(f"unsupported intent field: {self.field}")
        if self.op is IntentOperationType.UNSET and self.value is not None:
            raise ValueError("UNSET value must be null")
        if self.op is IntentOperationType.REMOVE and self.field not in COLLECTION_FIELDS:
            raise ValueError("REMOVE only supports collection fields")
        if self.strength in {RequirementStrength.REQUIRED, RequirementStrength.EXCLUDED}:
            if self.source not in {
                IntentSource.CURRENT_USER_INPUT,
                IntentSource.SESSION_INTENT,
            }:
                raise ValueError("profile/default/LLM cannot create hard requirements")
            if self.source is IntentSource.CURRENT_USER_INPUT and not self.explicit:
                raise ValueError("hard requirements must be explicit")
        return self

    def semantic_key(self) -> tuple[str, str, str, str]:
        return (self.field, repr(self.value), self.strength.value, self.source.value)


class IntentDelta(BaseModel):
    intent_kind: IntentKind = IntentKind.HOTEL_DISCOVERY
    operations: list[IntentOperation] = Field(default_factory=list)
    referenced_hotel_rank: int | None = Field(default=None, ge=1, le=100)
    referenced_hotel_uid: str | None = None
    needs_clarification: bool = False
    clarify_reason: str | None = None
    unsupported_reason: str | None = None
    parser_version: str = "intent_v3_rule_1"

    @model_validator(mode="after")
    def validate_delta(self) -> IntentDelta:
        if self.needs_clarification and not self.clarify_reason:
            raise ValueError("clarify_reason is required")
        if self.intent_kind is IntentKind.UNSUPPORTED and not self.unsupported_reason:
            raise ValueError("unsupported_reason is required")
        return self


class EffectiveIntentV3(BaseModel):
    intent_kind: IntentKind = IntentKind.HOTEL_DISCOVERY
    slot_values: dict[str, Any] = Field(default_factory=dict)
    slot_sources: dict[str, IntentSource] = Field(default_factory=dict)
    slot_confidences: dict[str, float] = Field(default_factory=dict)
    explicit_fields: list[str] = Field(default_factory=list)
    hard_requirement_candidates: list[IntentOperation] = Field(default_factory=list)
    exclusion_candidates: list[IntentOperation] = Field(default_factory=list)
    soft_preference_candidates: list[IntentOperation] = Field(default_factory=list)
    referenced_hotel_uid: str | None = None
    capability_requests: list[str] = Field(default_factory=list)
    intent_version: str = "intent_v3_1"
    state_version: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_slots(self) -> EffectiveIntentV3:
        unknown = set(self.slot_values) - ALLOWED_INTENT_FIELDS
        if unknown:
            raise ValueError(f"unknown slot fields: {sorted(unknown)}")
        if set(self.slot_sources) - set(self.slot_values):
            raise ValueError("slot source exists without slot value")
        if set(self.slot_confidences) - set(self.slot_values):
            raise ValueError("slot confidence exists without slot value")
        return self


class IntentParseResult(BaseModel):
    delta: IntentDelta
    effective: EffectiveIntentV3
    rejected_operations: list[str] = Field(default_factory=list)
