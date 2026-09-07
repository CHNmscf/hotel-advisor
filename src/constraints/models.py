"""Constraint contracts and three-valued eligibility decisions."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ConstraintKind(StrEnum):
    REQUIRED = "required"
    EXCLUDED = "excluded"
    PREFERRED = "preferred"
    SYSTEM_POLICY = "system_policy"


class ConstraintOperator(StrEnum):
    EQ = "eq"
    NE = "ne"
    IN = "in"
    NOT_IN = "not_in"
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    GTE = "gte"
    LTE = "lte"
    BETWEEN = "between"
    WITHIN_DISTANCE = "within_distance"


class UnknownPolicy(StrEnum):
    EXCLUDE = "exclude"
    EXCLUDE_FROM_MAIN = "exclude_from_main"
    ALLOW_WITH_WARNING = "allow_with_warning"
    IGNORE_FOR_RANKING = "ignore_for_ranking"


class Constraint(BaseModel):
    constraint_id: str
    kind: ConstraintKind
    field: str
    operator: ConstraintOperator
    expected: Any
    source: str
    source_confidence: float = Field(default=1.0, ge=0, le=1)
    unknown_policy: UnknownPolicy = UnknownPolicy.EXCLUDE_FROM_MAIN
    fact_type: str
    capability: str
    evidence_span_digest: str | None = None


class ConstraintCompilation(BaseModel):
    constraints: list[Constraint] = Field(default_factory=list)
    capability_gaps: list[str] = Field(default_factory=list)
    conflicts: list[list[str]] = Field(default_factory=list)
    status: str = "executable"
    policy_version: str = "constraint_v1"

    @model_validator(mode="after")
    def validate_status(self) -> ConstraintCompilation:
        if self.conflicts and self.status != "constraint_conflict":
            raise ValueError("conflicts require constraint_conflict status")
        return self


class ConstraintFact(BaseModel):
    hotel_uid: str
    fact_type: str
    value: Any = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    status: str = "unknown"
    source_type: str = "none"
    source_ref: str | None = None
    observed_at: datetime | None = None
    expires_at: datetime | None = None


class ConstraintResult(BaseModel):
    constraint_id: str
    hotel_uid: str
    status: str
    reason_code: str
    fact_source: str | None = None
    fact_ref: str | None = None
    fact_confidence: float = Field(default=0.0, ge=0, le=1)


class EligibilityDecision(BaseModel):
    decision_id: str
    hotel_uid: str
    eligibility: str
    results: list[ConstraintResult] = Field(default_factory=list)
    rejected_reasons: list[str] = Field(default_factory=list)
    unverified_constraints: list[str] = Field(default_factory=list)
    satisfied_constraints: list[str] = Field(default_factory=list)
    policy_version: str = "constraint_v1"
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
