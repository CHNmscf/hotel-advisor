"""综合评分加权算法 — DEV_SPEC §5.6.1

实现 final_score = w_price * price_score + w_review * review_score + w_visual * visual_score
权重从 settings.yaml 中读取，支持按场景动态调整。
"""

from __future__ import annotations

from src.core.settings import get_settings
from src.core.types import Recommendation, Score, ScoreWeights, TravelScenario


# ── 场景权重映射 ──────────────────────────────────────────────────────────────

SCENARIO_WEIGHTS: dict[TravelScenario, ScoreWeights] = {
    TravelScenario.BUSINESS: ScoreWeights(price=0.3, review=0.4, visual=0.3),
    TravelScenario.FAMILY: ScoreWeights(price=0.3, review=0.4, visual=0.3),
    TravelScenario.COUPLE: ScoreWeights(price=0.2, review=0.3, visual=0.5),
    TravelScenario.BUDGET: ScoreWeights(price=0.6, review=0.3, visual=0.1),
    TravelScenario.LEISURE: ScoreWeights(price=0.4, review=0.3, visual=0.3),
}


def get_weights(scenario: TravelScenario = TravelScenario.UNKNOWN) -> ScoreWeights:
    """根据场景获取评分权重，UNKNOWN 使用配置文件默认值"""
    if scenario != TravelScenario.UNKNOWN and scenario in SCENARIO_WEIGHTS:
        return SCENARIO_WEIGHTS[scenario]
    cfg = get_settings().agents.score_weights
    return ScoreWeights(price=cfg.price, review=cfg.review, visual=cfg.visual)


def compute_final_scores(
    scores: list[Score],
    scenario: TravelScenario = TravelScenario.UNKNOWN,
) -> list[Score]:
    """批量计算综合分并按 final_score 降序排序"""
    weights = get_weights(scenario)
    for s in scores:
        s.compute_final(weights)
    return sorted(scores, key=lambda s: s.final_score, reverse=True)


def rank_recommendations(
    recommendations: list[Recommendation],
    scenario: TravelScenario = TravelScenario.UNKNOWN,
    top_k: int | None = None,
) -> list[Recommendation]:
    """对推荐列表重新计算综合分、排序并截取 Top K"""
    weights = get_weights(scenario)
    for rec in recommendations:
        rec.score.compute_final(weights)
    recommendations.sort(key=lambda r: r.score.final_score, reverse=True)

    if top_k is None:
        top_k = get_settings().agents.top_k

    results = recommendations[:top_k]
    for i, rec in enumerate(results, start=1):
        rec.rank = i
    return results
