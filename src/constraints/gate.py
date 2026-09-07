"""Candidate eligibility gate executed before recommendation scoring."""

from __future__ import annotations

import uuid

from src.constraints.evaluator import ConstraintEvaluator
from src.constraints.fact_resolver import ConstraintFactResolver
from src.constraints.models import (
    ConstraintCompilation,
    ConstraintKind,
    EligibilityDecision,
    UnknownPolicy,
)
from src.core.types import Hotel, HotelReputationSnapshot, VisualAssessment


class ConstraintGate:
    def __init__(
        self,
        resolver: ConstraintFactResolver | None = None,
        evaluator: ConstraintEvaluator | None = None,
    ) -> None:
        self.resolver = resolver or ConstraintFactResolver()
        self.evaluator = evaluator or ConstraintEvaluator()

    def evaluate_candidates(
        self,
        hotels: list[Hotel],
        compilation: ConstraintCompilation,
        *,
        reputations: dict[str, HotelReputationSnapshot] | None = None,
        visuals: dict[str, VisualAssessment] | None = None,
    ) -> tuple[list[Hotel], list[Hotel], list[EligibilityDecision]]:
        reputations = reputations or {}
        visuals = visuals or {}
        eligible: list[Hotel] = []
        unverified: list[Hotel] = []
        decisions: list[EligibilityDecision] = []
        for hotel in hotels:
            results = []
            rejected = []
            unknown = []
            satisfied = []
            hard_constraints = [
                item
                for item in compilation.constraints
                if item.kind is not ConstraintKind.PREFERRED
            ]
            for constraint in compilation.constraints:
                fact = self.resolver.resolve(
                    hotel,
                    constraint,
                    reputation=reputations.get(hotel.id),
                    visual=visuals.get(hotel.id),
                )
                result = self.evaluator.evaluate(constraint, fact)
                results.append(result)
                if (
                    result.status == "satisfied"
                    and constraint.kind is not ConstraintKind.SYSTEM_POLICY
                ):
                    satisfied.append(str(constraint.expected))
                elif result.status == "violated" and constraint in hard_constraints:
                    rejected.append(constraint.constraint_id)
                elif (
                    result.status == "unknown"
                    and constraint in hard_constraints
                    and constraint.unknown_policy
                    in {UnknownPolicy.EXCLUDE, UnknownPolicy.EXCLUDE_FROM_MAIN}
                ):
                    unknown.append(constraint.constraint_id)
            eligibility = "ineligible" if rejected else "unverified" if unknown else "eligible"
            decision = EligibilityDecision(
                decision_id=uuid.uuid4().hex,
                hotel_uid=hotel.id,
                eligibility=eligibility,
                results=results,
                rejected_reasons=rejected,
                unverified_constraints=unknown,
                satisfied_constraints=list(dict.fromkeys(satisfied)),
                policy_version=compilation.policy_version,
            )
            decisions.append(decision)
            if eligibility == "eligible":
                eligible.append(hotel)
            elif eligibility == "unverified":
                unverified.append(hotel)
        return eligible, unverified, decisions
