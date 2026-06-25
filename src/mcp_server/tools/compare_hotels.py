"""compare_hotels MCP Tool — 横向对比工具

接收 2~5 家酒店信息，调用三路评分后横向对比，
输出每家酒店的三维评分差异和综合推荐。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from src.core.scoring import compute_final_scores, get_weights
from src.core.types import Hotel, HotelPrice, Platform, Score, TravelScenario
from src.skills.calculate_price_score import CalculatePriceScore

logger = logging.getLogger(__name__)

COMPARE_HOTELS_SCHEMA = {
    "description": (
        "横向对比 2~5 家酒店。"
        "输入酒店列表（含名称、价格等信息），"
        "返回各维度评分对比和综合推荐排序。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "hotels": {
                "type": "array",
                "description": "要对比的酒店列表",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "酒店名称"},
                        "city": {"type": "string", "description": "城市"},
                        "star": {"type": "integer", "description": "星级 1-5"},
                        "rating": {"type": "number", "description": "评分 0-5"},
                        "prices": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "platform": {"type": "string"},
                                    "room_type": {"type": "string"},
                                    "price": {"type": "number"},
                                },
                            },
                        },
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["name"],
                },
                "minItems": 2,
                "maxItems": 5,
            },
            "scenario": {
                "type": "string",
                "description": "出行场景 (business/leisure/family/couple/budget)",
            },
            "budget_max": {
                "type": "number",
                "description": "预算上限",
            },
        },
        "required": ["hotels"],
    },
}


async def handle_compare_hotels(arguments: dict) -> str:
    """执行酒店横向对比"""
    raw_hotels = arguments.get("hotels", [])
    if len(raw_hotels) < 2:
        return json.dumps({"error": "至少需要 2 家酒店进行对比"}, ensure_ascii=False)

    scenario_str = arguments.get("scenario", "unknown")
    try:
        scenario = TravelScenario(scenario_str)
    except ValueError:
        scenario = TravelScenario.UNKNOWN

    budget_max = arguments.get("budget_max")

    # 构建 Hotel 对象
    hotels = _parse_hotels(raw_hotels)

    # 计算 price_score
    price_skill = CalculatePriceScore()
    price_scores = await price_skill.execute(hotels=hotels, budget_max=budget_max)

    # 构建 Score 列表（review/visual 暂用 rating 估算）
    scores: list[Score] = []
    for hotel in hotels:
        review_est = (hotel.rating or 3.0) / 5.0 * 100  # 用评分估算
        visual_est = (hotel.star or 3) / 5.0 * 100 if hotel.star else 50.0

        score = Score(
            hotel_id=hotel.id,
            price_score=price_scores.get(hotel.id, 50.0),
            review_score=min(review_est, 100),
            visual_score=min(visual_est, 100),
        )
        scores.append(score)

    # 计算综合分
    ranked = compute_final_scores(scores, scenario)

    # 获取权重
    weights = get_weights(scenario)

    # 组装对比结果
    score_map = {s.hotel_id: s for s in ranked}
    comparison = []
    for i, hotel in enumerate(hotels):
        s = score_map.get(hotel.id)
        comparison.append({
            "name": hotel.name,
            "city": hotel.city,
            "star": hotel.star,
            "rating": hotel.rating,
            "min_price": hotel.min_price,
            "tags": hotel.tags,
            "scores": {
                "price": s.price_score if s else 0,
                "review": s.review_score if s else 0,
                "visual": s.visual_score if s else 0,
                "final": s.final_score if s else 0,
            },
        })

    # 按 final_score 排序
    comparison.sort(key=lambda x: x["scores"]["final"], reverse=True)

    # 找出各维度最优
    best_price = max(comparison, key=lambda x: x["scores"]["price"])["name"]
    best_review = max(comparison, key=lambda x: x["scores"]["review"])["name"]
    best_visual = max(comparison, key=lambda x: x["scores"]["visual"])["name"]
    best_overall = comparison[0]["name"]

    result = {
        "scenario": scenario.value,
        "weights": {"price": weights.price, "review": weights.review, "visual": weights.visual},
        "comparison": comparison,
        "highlights": {
            "best_overall": best_overall,
            "best_price": best_price,
            "best_review": best_review,
            "best_visual": best_visual,
        },
    }

    return json.dumps(result, ensure_ascii=False, indent=2)


def _parse_hotels(raw_list: list[dict]) -> list[Hotel]:
    """将 MCP 输入解析为 Hotel 列表"""
    import uuid

    hotels: list[Hotel] = []
    for item in raw_list:
        prices = []
        for p in item.get("prices", []):
            try:
                platform = Platform(p.get("platform", "other"))
            except ValueError:
                platform = Platform.OTHER
            prices.append(
                HotelPrice(
                    platform=platform,
                    room_type=p.get("room_type", "标准间"),
                    price=float(p.get("price", 0)),
                )
            )

        hotels.append(
            Hotel(
                id=uuid.uuid4().hex[:12],
                name=item.get("name", "未知酒店"),
                city=item.get("city", ""),
                star=item.get("star"),
                rating=item.get("rating"),
                prices=prices,
                tags=item.get("tags", []),
            )
        )

    return hotels
