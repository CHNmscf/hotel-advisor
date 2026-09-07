"""Ground structured recommendations before returning them to users."""

from __future__ import annotations

import re
from typing import Any

from src.core.types import Recommendation
from src.security.models import OutputGuardResult
from src.security.url_policy import URLPolicy

_HTML = re.compile(r"<[^>]*>")
_CRITICAL_CLAIMS = {
    "有电梯": "elevator",
    "免费停车": "parking",
    "最低价": "live_price",
    "保证有房": "availability",
    "预订成功": "booking",
}


class OutputGuard:
    def __init__(self, url_policy: URLPolicy | None = None) -> None:
        self.url_policy = url_policy or URLPolicy()

    def guard(
        self,
        recommendations: list[Recommendation],
        *,
        candidate_uids: set[str],
        eligibility_by_hotel: dict[str, Any] | None = None,
        enforce_eligibility: bool = True,
    ) -> OutputGuardResult:
        eligibility_by_hotel = eligibility_by_hotel or {}
        safe: list[Recommendation] = []
        removed_hotels: list[str] = []
        removed_claims: list[str] = []
        seen: set[str] = set()
        for recommendation in recommendations:
            hotel_uid = recommendation.hotel.id
            if hotel_uid not in candidate_uids or hotel_uid in seen:
                removed_hotels.append(hotel_uid)
                continue
            eligibility = eligibility_by_hotel.get(hotel_uid)
            eligibility_value = getattr(eligibility, "eligibility", eligibility)
            if enforce_eligibility and eligibility_value in {"ineligible", "unverified"}:
                removed_hotels.append(hotel_uid)
                continue
            seen.add(hotel_uid)

            safe_links = []
            for link in recommendation.outbound_links:
                decision = self.url_policy.evaluate(link.url)
                if decision.allowed:
                    safe_links.append(link.model_copy(update={"url": decision.normalized_url}))

            satisfied = set()
            if recommendation.decision:
                satisfied.update(recommendation.decision.satisfied_constraints)
            reason = _HTML.sub("", recommendation.reason)
            clauses = re.split(r"[；。]", reason)
            kept = []
            for clause in clauses:
                unsupported = [
                    claim
                    for claim, fact in _CRITICAL_CLAIMS.items()
                    if claim in clause and fact not in satisfied
                ]
                if unsupported:
                    removed_claims.extend(unsupported)
                elif clause.strip():
                    kept.append(clause.strip())
            safe.append(
                recommendation.model_copy(
                    update={
                        "reason": "；".join(kept) or "基于当前可验证资料生成的结构化推荐",
                        "outbound_links": safe_links,
                        "hotel": recommendation.hotel.model_copy(
                            update={"outbound_links": safe_links}
                        ),
                    }
                )
            )
        return OutputGuardResult(
            accepted=True,
            recommendations=safe,
            removed_hotel_uids=removed_hotels,
            removed_claims=removed_claims,
        )
