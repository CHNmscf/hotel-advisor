"""Deterministic request-level constraint conflict detection."""

from __future__ import annotations

from src.constraints.models import Constraint, ConstraintKind


def detect_conflicts(constraints: list[Constraint]) -> list[list[str]]:
    conflicts: list[list[str]] = []
    for index, left in enumerate(constraints):
        if left.kind is ConstraintKind.PREFERRED:
            continue
        for right in constraints[index + 1 :]:
            if right.kind is ConstraintKind.PREFERRED or left.field != right.field:
                continue
            same_value = left.expected == right.expected
            required_excluded = {
                left.kind,
                right.kind,
            } == {ConstraintKind.REQUIRED, ConstraintKind.EXCLUDED}
            contradictory_required = (
                left.kind is ConstraintKind.REQUIRED
                and right.kind is ConstraintKind.REQUIRED
                and left.operator.value == right.operator.value == "eq"
                and not same_value
                and left.field in {"brand", "hotel_type", "hotel_uid", "city"}
            )
            if (same_value and required_excluded) or contradictory_required:
                conflicts.append([left.constraint_id, right.constraint_id])
    return conflicts
