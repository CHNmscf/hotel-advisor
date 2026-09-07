"""Three-valued evaluation. Unknown can never be promoted by scoring."""

from __future__ import annotations

from datetime import UTC, datetime
from math import hypot
from typing import Any

from src.constraints.models import (
    Constraint,
    ConstraintFact,
    ConstraintKind,
    ConstraintOperator,
    ConstraintResult,
)


def _predicate(operator: ConstraintOperator, actual: Any, expected: Any) -> bool:
    if operator is ConstraintOperator.EQ:
        return actual == expected
    if operator is ConstraintOperator.NE:
        return actual != expected
    if operator is ConstraintOperator.IN:
        return actual in expected
    if operator is ConstraintOperator.NOT_IN:
        return actual not in expected
    if operator is ConstraintOperator.CONTAINS:
        return expected in actual
    if operator is ConstraintOperator.NOT_CONTAINS:
        return expected not in actual
    if operator is ConstraintOperator.GTE:
        return actual >= expected
    if operator is ConstraintOperator.LTE:
        return actual <= expected
    if operator is ConstraintOperator.BETWEEN:
        return expected[0] <= actual <= expected[1]
    if operator is ConstraintOperator.WITHIN_DISTANCE:
        return hypot(actual[0] - expected[0], actual[1] - expected[1]) <= expected[2]
    raise ValueError(f"unsupported operator: {operator}")


class ConstraintEvaluator:
    def evaluate(self, constraint: Constraint, fact: ConstraintFact) -> ConstraintResult:
        if fact.status != "known" or fact.value is None:
            return self._result(constraint, fact, "unknown", f"fact_{fact.status}")
        if fact.expires_at:
            expires = fact.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            if expires <= datetime.now(UTC):
                return self._result(constraint, fact, "unknown", "fact_stale")
        try:
            matched = _predicate(constraint.operator, fact.value, constraint.expected)
        except (TypeError, ValueError, IndexError):
            return self._result(constraint, fact, "unknown", "fact_type_mismatch")
        inverse = constraint.kind in {ConstraintKind.EXCLUDED, ConstraintKind.SYSTEM_POLICY}
        satisfied = not matched if inverse else matched
        return self._result(
            constraint,
            fact,
            "satisfied" if satisfied else "violated",
            "predicate_satisfied" if satisfied else "predicate_violated",
        )

    @staticmethod
    def _result(
        constraint: Constraint,
        fact: ConstraintFact,
        status: str,
        reason: str,
    ) -> ConstraintResult:
        return ConstraintResult(
            constraint_id=constraint.constraint_id,
            hotel_uid=fact.hotel_uid,
            status=status,
            reason_code=reason,
            fact_source=fact.source_type if fact.source_type != "none" else None,
            fact_ref=fact.source_ref,
            fact_confidence=fact.confidence,
        )
