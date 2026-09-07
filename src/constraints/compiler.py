"""Compile Intent V3 candidates into versioned constraints."""

from __future__ import annotations

import hashlib

from src.constraints.capability_registry import supports
from src.constraints.conflict_detector import detect_conflicts
from src.constraints.models import (
    Constraint,
    ConstraintCompilation,
    ConstraintKind,
    ConstraintOperator,
    UnknownPolicy,
)
from src.core.settings import ConstraintsConfig, ReleaseScopeConfig, get_settings
from src.intent_v3.models import EffectiveIntentV3, IntentOperation, RequirementStrength

_CAPABILITY_BY_FIELD = {
    "facility": "facility",
    "brand": "brand",
    "hotel_type": "hotel_type",
    "quiet": "quiet",
    "hygiene": "hygiene",
    "visual_style": "visual_style",
    "renovation_recency": "renovation_recency",
    "excluded_hotel_uid": "hotel_uid",
    "hotel_uid": "hotel_uid",
    "budget_min": "live_price",
    "budget_max": "live_price",
}


class ConstraintCompiler:
    def __init__(
        self,
        config: ConstraintsConfig | None = None,
        release_scope: ReleaseScopeConfig | None = None,
    ) -> None:
        settings = get_settings()
        self.config = config or settings.constraints
        self.release_scope = release_scope or settings.release_scope

    def compile(self, intent: EffectiveIntentV3) -> ConstraintCompilation:
        constraints: list[Constraint] = []
        capability_gaps: list[str] = []
        candidates = (
            intent.hard_requirement_candidates
            + intent.exclusion_candidates
            + intent.soft_preference_candidates
        )
        for operation in candidates:
            constraint = self._compile_operation(operation, len(constraints))
            if not constraint:
                continue
            if not supports(constraint.capability):
                capability_gaps.append(f"{constraint.capability}_unavailable")
                continue
            constraints.append(constraint)

        for capability in intent.capability_requests:
            if not supports(capability):
                capability_gaps.append(f"{capability}_unavailable")

        # Current product policy always excludes hourly-room products.
        constraints.append(
            Constraint(
                constraint_id="system:exclude_hourly_room",
                kind=ConstraintKind.SYSTEM_POLICY,
                field="hotel_type",
                operator=ConstraintOperator.IN,
                expected=["hourly_room", "rest_room"],
                source="system_policy",
                source_confidence=1.0,
                unknown_policy=UnknownPolicy.EXCLUDE_FROM_MAIN,
                fact_type="hotel_type",
                capability="hotel_type",
            )
        )

        conflicts = detect_conflicts(constraints)
        status = "constraint_conflict" if conflicts else "executable"
        location = str(intent.slot_values.get("location") or "")
        if location and self._explicit_other_city(location):
            status = "unsupported_scope"
            capability_gaps.append("launch_city_only")
        if any(
            item.strength is RequirementStrength.REQUIRED
            and _CAPABILITY_BY_FIELD.get(item.field) == "live_price"
            for item in candidates
        ):
            status = "unsupported_capability"
        return ConstraintCompilation(
            constraints=constraints[: self.config.max_constraints_per_request],
            capability_gaps=list(dict.fromkeys(capability_gaps)),
            conflicts=conflicts,
            status=status,
            policy_version=self.config.policy_version,
        )

    def _compile_operation(self, operation: IntentOperation, index: int) -> Constraint | None:
        capability = _CAPABILITY_BY_FIELD.get(operation.field)
        if not capability:
            return None
        kind = {
            RequirementStrength.REQUIRED: ConstraintKind.REQUIRED,
            RequirementStrength.EXCLUDED: ConstraintKind.EXCLUDED,
            RequirementStrength.PREFERRED: ConstraintKind.PREFERRED,
        }[operation.strength]
        operator = (
            ConstraintOperator.CONTAINS if operation.field == "facility" else ConstraintOperator.EQ
        )
        if operation.field == "excluded_hotel_uid":
            operator = ConstraintOperator.EQ
        digest = (
            hashlib.sha256(operation.evidence_span.encode("utf-8")).hexdigest()[:12]
            if operation.evidence_span
            else None
        )
        unknown_policy = (
            UnknownPolicy.IGNORE_FOR_RANKING
            if kind is ConstraintKind.PREFERRED
            else UnknownPolicy(self.config.strict_required_unknown_policy)
        )
        return Constraint(
            constraint_id=f"user:{index}:{operation.field}:{digest or 'state'}",
            kind=kind,
            field=operation.field,
            operator=operator,
            expected=operation.value,
            source=operation.source.value,
            source_confidence=operation.confidence,
            unknown_policy=unknown_policy,
            fact_type="hotel_uid" if operation.field == "excluded_hotel_uid" else capability,
            capability=capability,
            evidence_span_digest=digest,
        )

    def _explicit_other_city(self, location: str) -> bool:
        known_other = {"北京", "上海", "杭州", "广州", "深圳", "成都", "武汉", "长沙"}
        return (
            any(city in location for city in known_other)
            and self.release_scope.launch_city not in location
        )
