"""酒店相关的请求/响应 Pydantic 模型"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from src.core.types import (
    Hotel,
    HotelPrice,
    HotelQualitySnapshot,
    HotelReputationSnapshot,
    OutboundLink,
    VisualAssessment,
)


class PriceSummary(BaseModel):
    """价格摘要"""

    platform_count: int = 0
    min_price: Optional[float] = None
    best_platform: Optional[str] = None
    max_saving: Optional[float] = None
    saving_tip: Optional[str] = None


class HotelDetailResponse(BaseModel):
    """酒店详情响应"""

    hotel: Hotel
    prices: list[HotelPrice] = Field(default_factory=list)
    price_summary: PriceSummary = Field(default_factory=PriceSummary)
    check_in: Optional[str] = None
    check_out: Optional[str] = None
    date_source: Optional[str] = None
    price_status: str = "feature_disabled"
    reputation: Optional[HotelReputationSnapshot] = None
    quality: Optional[HotelQualitySnapshot] = None
    visual_assessment: Optional[VisualAssessment] = None
    outbound_links: list[OutboundLink] = Field(default_factory=list)


class CompareRequest(BaseModel):
    """横向对比请求"""

    hotel_ids: list[str] = Field(default_factory=list, min_length=0, max_length=5)
    hotels: list[dict[str, Any]] = Field(default_factory=list)
    scenario: str = "unknown"
    budget_max: Optional[float] = None


class HotelScoreComparison(BaseModel):
    """单家酒店的对比数据"""

    name: str
    city: str = ""
    star: Optional[int] = None
    rating: Optional[float] = None
    min_price: Optional[float] = None
    tags: list[str] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)


class CompareHighlights(BaseModel):
    """各维度最优酒店"""

    best_overall: str = ""
    best_price: str = ""
    best_review: str = ""
    best_visual: str = ""


class CompareResponse(BaseModel):
    """横向对比响应"""

    scenario: str = "unknown"
    weights: dict[str, float] = Field(default_factory=dict)
    comparison: list[HotelScoreComparison] = Field(default_factory=list)
    highlights: CompareHighlights = Field(default_factory=CompareHighlights)
