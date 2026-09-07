"""搜索查询模板引擎 (Phase H)

根据城市→商圈→酒店三级层次，生成多角度搜索关键词列表。
支持 10 类模板：发现型、品牌型、负面型、维度型（多子类）、场景型。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Sequence

logger = logging.getLogger(__name__)


# ── 模板类型定义 ─────────────────────────────────────────────────────────────


@dataclass
class SeedHotel:
    """种子酒店信息"""

    name: str
    city: str
    district: str = ""


@dataclass
class GeneratedQuery:
    """生成的搜索查询"""

    query: str
    template_type: str
    hotel_name: str = ""
    city: str = ""
    district: str = ""


# ── 模板常量 ─────────────────────────────────────────────────────────────────

# 发现型：用于发现商圈内酒店
DISCOVERY_TEMPLATES: list[str] = [
    "{city} {district} 酒店 推荐",
    "{city} {district} 住宿 攻略",
    "{city} {district} 酒店 哪家好",
]

# 品牌型：针对具体酒店的综合评价
BRAND_TEMPLATES: list[str] = [
    "{hotel_name} 评价",
    "{hotel_name} 怎么样",
    "{hotel_name} 入住体验",
]

# 负面型：获取负面信息以平衡情绪
NEGATIVE_TEMPLATES: list[str] = [
    "{hotel_name} 差评",
    "{hotel_name} 缺点",
    "{hotel_name} 不好",
]

# 维度型：按具体评价维度搜索
DIMENSION_TEMPLATES: list[str] = [
    "{hotel_name} 卫生",
    "{hotel_name} 隔音",
    "{hotel_name} 早餐",
    "{hotel_name} 位置 交通",
    "{hotel_name} 服务",
    "{hotel_name} 设施",
]

# 场景型：按出行场景搜索
SCENARIO_TEMPLATES: list[str] = [
    "{hotel_name} 亲子",
    "{hotel_name} 商务 出差",
    "{hotel_name} 情侣",
]


# ── 默认配置 ─────────────────────────────────────────────────────────────────


@dataclass
class QueryTemplateConfig:
    """模板引擎配置"""

    enable_discovery: bool = True
    enable_brand: bool = True
    enable_negative: bool = True
    enable_dimension: bool = True
    enable_scenario: bool = True
    max_queries_per_hotel: int = 15
    custom_templates: list[str] = field(default_factory=list)


# ── 核心生成逻辑 ─────────────────────────────────────────────────────────────


def generate_discovery_queries(
    city: str,
    districts: Sequence[str],
) -> list[GeneratedQuery]:
    """生成发现型查询（城市+商圈级别）"""
    queries: list[GeneratedQuery] = []
    for district in districts:
        for tpl in DISCOVERY_TEMPLATES:
            q = tpl.format(city=city, district=district)
            queries.append(
                GeneratedQuery(
                    query=q,
                    template_type="discovery",
                    city=city,
                    district=district,
                )
            )
    return queries


def generate_hotel_queries(
    hotel: SeedHotel,
    config: QueryTemplateConfig | None = None,
) -> list[GeneratedQuery]:
    """为单家酒店生成多角度搜索查询

    Args:
        hotel: 种子酒店信息
        config: 模板配置，None 使用默认配置

    Returns:
        生成的查询列表，数量不超过 config.max_queries_per_hotel
    """
    cfg = config or QueryTemplateConfig()
    queries: list[GeneratedQuery] = []

    def _add(templates: list[str], ttype: str) -> None:
        for tpl in templates:
            q = tpl.format(
                hotel_name=hotel.name,
                city=hotel.city,
                district=hotel.district,
            )
            queries.append(
                GeneratedQuery(
                    query=q,
                    template_type=ttype,
                    hotel_name=hotel.name,
                    city=hotel.city,
                    district=hotel.district,
                )
            )

    if cfg.enable_brand:
        _add(BRAND_TEMPLATES, "brand")
    if cfg.enable_negative:
        _add(NEGATIVE_TEMPLATES, "negative")
    if cfg.enable_dimension:
        _add(DIMENSION_TEMPLATES, "dimension")
    if cfg.enable_scenario:
        _add(SCENARIO_TEMPLATES, "scenario")
    if cfg.custom_templates:
        _add(cfg.custom_templates, "custom")

    # 限制总数
    if len(queries) > cfg.max_queries_per_hotel:
        queries = queries[: cfg.max_queries_per_hotel]

    return queries


def generate_all_queries(
    hotels: Sequence[SeedHotel],
    districts_by_city: dict[str, list[str]] | None = None,
    config: QueryTemplateConfig | None = None,
) -> list[GeneratedQuery]:
    """为所有种子酒店批量生成搜索查询

    Args:
        hotels: 种子酒店列表
        districts_by_city: 按城市分组的商圈列表（用于发现型查询）
        config: 模板配置

    Returns:
        所有生成的查询列表
    """
    cfg = config or QueryTemplateConfig()
    all_queries: list[GeneratedQuery] = []

    # 发现型查询（城市+商圈级别）
    if cfg.enable_discovery and districts_by_city:
        for city, districts in districts_by_city.items():
            all_queries.extend(generate_discovery_queries(city, districts))

    # 酒店级查询
    for hotel in hotels:
        hotel_queries = generate_hotel_queries(hotel, cfg)
        all_queries.extend(hotel_queries)

    logger.info(
        "Generated %d queries for %d hotels", len(all_queries), len(hotels)
    )
    return all_queries
