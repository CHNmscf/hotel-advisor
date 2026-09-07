"""营销描述与多图客观维度的一致性校验。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ClaimConsistencyResult:
    score: float | None
    supported: list[str] = field(default_factory=list)
    contradicted: list[str] = field(default_factory=list)
    insufficient: list[str] = field(default_factory=list)
    penalty: float = 0.0


def evaluate_claims(
    claims: list[str],
    dimension_scores: dict[str, float],
    *,
    visual_confidence: float,
    max_penalty: float = 12.0,
) -> ClaimConsistencyResult:
    normalized = {claim.strip().lower() for claim in claims if claim.strip()}
    if not normalized:
        return ClaimConsistencyResult(score=None)
    if visual_confidence < 0.6:
        return ClaimConsistencyResult(score=None, insufficient=sorted(normalized))

    supported: list[str] = []
    contradicted: list[str] = []
    insufficient: list[str] = []
    maintenance = dimension_scores.get("maintenance_newness")
    design = dimension_scores.get("design_coherence")
    uniqueness = dimension_scores.get("scene_uniqueness")

    for claim in sorted(normalized):
        if claim in {"modern", "现代", "newly_renovated", "新装修"}:
            if maintenance is None or design is None:
                insufficient.append(claim)
            elif maintenance >= 70 and design >= 65:
                supported.append(claim)
            elif maintenance < 50 or design < 50:
                contradicted.append(claim)
            else:
                insufficient.append(claim)
        elif claim in {"luxury", "豪华"}:
            if design is None:
                insufficient.append(claim)
            elif design >= 75:
                supported.append(claim)
            elif design < 55:
                contradicted.append(claim)
            else:
                insufficient.append(claim)
        elif claim in {"river_view", "江景", "景观"}:
            if uniqueness is None:
                insufficient.append(claim)
            elif uniqueness >= 70:
                supported.append(claim)
            else:
                contradicted.append(claim)
        else:
            insufficient.append(claim)

    assessed = len(supported) + len(contradicted)
    score = len(supported) / assessed if assessed else None
    penalty = min(max_penalty, max_penalty * len(contradicted) / max(1, len(normalized)))
    return ClaimConsistencyResult(
        score=score,
        supported=supported,
        contradicted=contradicted,
        insufficient=insufficient,
        penalty=penalty,
    )
