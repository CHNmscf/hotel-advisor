"""get_hotel_detail MCP Tool — 酒店详情 + 跨平台比价

通过搜索引擎获取指定酒店的详细信息和多平台价格，
返回结构化的酒店详情。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from src.core.types import Hotel, HotelPrice, Platform
from src.skills.fetch_platform_prices import FetchPlatformPrices

logger = logging.getLogger(__name__)

GET_HOTEL_DETAIL_SCHEMA = {
    "description": (
        "获取指定酒店的详细信息，包含跨平台比价。"
        "输入酒店名称和城市，返回酒店信息和各平台房型价格。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "hotel_name": {
                "type": "string",
                "description": "酒店名称",
            },
            "city": {
                "type": "string",
                "description": "酒店所在城市",
            },
            "check_in": {
                "type": "string",
                "description": "入住日期 YYYY-MM-DD（可选；提供后才查询实时价格）",
            },
            "check_out": {
                "type": "string",
                "description": "离店日期 YYYY-MM-DD（可选；提供后才查询实时价格）",
            },
        },
        "required": ["hotel_name"],
    },
}


async def handle_get_hotel_detail(arguments: dict) -> str:
    """获取酒店详情"""
    hotel_name = arguments.get("hotel_name", "")
    city = arguments.get("city", "")
    check_in = arguments.get("check_in")
    check_out = arguments.get("check_out")

    if not hotel_name.strip():
        return json.dumps({"error": "hotel_name 不能为空"}, ensure_ascii=False)

    # 构建临时 Hotel 对象
    hotel = Hotel(
        id="detail_query",
        name=hotel_name,
        city=city,
    )

    price_status = "requires_dates"
    message = "请提供入住/离店日期后再查询实时价格。"
    if check_in and check_out:
        skill = FetchPlatformPrices()
        try:
            updated_hotels = await skill.execute(
                hotels=[hotel],
                check_in=check_in,
                check_out=check_out,
            )
            hotel = updated_hotels[0] if updated_hotels else hotel
            price_status = "available" if hotel.prices else "no_valid_prices"
            message = (
                "已获取有效过夜住宿价格。"
                if hotel.prices
                else "未查询到可确认的过夜住宿价格。"
            )
        except Exception as e:
            logger.warning("Failed to fetch prices for %s: %s", hotel_name, e)
            price_status = "fetch_failed"
            message = "实时价格查询失败，请稍后重试。"

    # 组装结果
    result: dict[str, Any] = {
        "hotel": {
            "name": hotel.name,
            "city": hotel.city,
            "address": hotel.address,
            "brand": hotel.brand,
            "star": hotel.star,
            "rating": hotel.rating,
            "tags": hotel.tags,
        },
        "prices": [
            {
                "platform": p.platform.value,
                "room_type": p.room_type,
                "price": p.price,
                "has_breakfast": p.has_breakfast,
                "url": p.url,
            }
            for p in hotel.prices
        ],
        "price_summary": _build_price_summary(hotel),
        "price_status": price_status,
        "check_in": check_in,
        "check_out": check_out,
        "date_source": "user_input" if check_in and check_out else "missing",
        "message": message,
    }

    return json.dumps(result, ensure_ascii=False, indent=2)


def _build_price_summary(hotel: Hotel) -> dict[str, Any]:
    """构建价格摘要"""
    if not hotel.prices:
        return {"message": "暂未获取到价格信息"}

    prices_by_platform: dict[str, list[float]] = {}
    for p in hotel.prices:
        name = p.platform.value
        prices_by_platform.setdefault(name, []).append(p.price)

    summary: dict[str, Any] = {
        "platform_count": len(prices_by_platform),
        "min_price": hotel.min_price,
        "best_platform": hotel.best_platform.value if hotel.best_platform else None,
        "platforms": {
            name: {"min": min(ps), "max": max(ps), "count": len(ps)}
            for name, ps in prices_by_platform.items()
        },
    }

    # 价差分析
    all_min = [min(ps) for ps in prices_by_platform.values()]
    if len(all_min) >= 2:
        sorted_prices = sorted(all_min)
        saving = sorted_prices[-1] - sorted_prices[0]
        summary["max_saving"] = saving
        summary["saving_tip"] = f"最多可省 ¥{saving:.0f}"

    return summary
