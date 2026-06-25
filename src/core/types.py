"""核心数据类型定义 — 智能酒店甄选系统

本模块定义了系统中所有核心业务实体的数据结构，
包括酒店、评分、推荐结果、搜索查询等。
所有类型均基于 Pydantic BaseModel，同时用于 API 校验和内部数据流转。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator


# ── 枚举类型 ──────────────────────────────────────────────────────────────────


class TravelScenario(str, Enum):
    """出行场景类型，用于动态调整评分权重"""

    BUSINESS = "business"
    LEISURE = "leisure"
    FAMILY = "family"
    COUPLE = "couple"
    BUDGET = "budget"
    UNKNOWN = "unknown"


class Platform(str, Enum):
    """OTA 平台标识"""

    MEITUAN = "meituan"
    CTRIP = "ctrip"
    DOUYIN = "douyin"
    FLIGGY = "fliggy"
    BOOKING = "booking"
    OTHER = "other"


class SearchStatus(str, Enum):
    """搜索请求的处理状态"""

    PENDING = "pending"
    CLARIFYING = "clarifying"  # 需要追问
    SEARCHING = "searching"
    SCORING = "scoring"
    COMPLETED = "completed"
    FAILED = "failed"


class SourceTier(str, Enum):
    """证据来源层级 (Phase H)"""

    SEARCH_API = "search_api"
    PUBLIC_GUIDE = "public_guide"
    USER_UPLOAD = "user_upload"
    MANUAL_VERIFICATION = "manual_verification"
    LICENSED = "licensed"


class EvidenceSentiment(str, Enum):
    """证据情绪极性 (Phase H)"""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    MIXED = "mixed"
    NEUTRAL = "neutral"


class EvidenceDimension(str, Enum):
    """证据评价维度 (Phase H)"""

    LOCATION = "location"
    SERVICE = "service"
    HYGIENE = "hygiene"
    FACILITY = "facility"
    NOISE = "noise"
    BREAKFAST = "breakfast"
    VALUE = "value"
    TRAFFIC = "traffic"
    FAMILY = "family"
    BUSINESS = "business"


# ── 酒店相关 ──────────────────────────────────────────────────────────────────


class HotelPrice(BaseModel):
    """单个平台的酒店价格信息"""

    platform: Platform
    room_type: str = Field(description="房型名称，如'大床房'、'双床房'")
    price: float = Field(ge=0, description="价格（人民币）")
    url: Optional[str] = Field(default=None, description="预订页面链接")
    has_breakfast: Optional[bool] = Field(default=None, description="是否含早餐")
    fetched_at: datetime = Field(default_factory=datetime.now)


class Hotel(BaseModel):
    """酒店实体 — 聚合多平台数据后的统一结构"""

    id: str = Field(description="酒店唯一标识（系统生成）")
    name: str = Field(description="酒店名称")
    address: str = Field(default="", description="详细地址")
    city: str = Field(default="", description="所在城市")
    brand: Optional[str] = Field(default=None, description="品牌（如全季、亚朵）")
    star: Optional[int] = Field(default=None, ge=1, le=5, description="星级 1~5")
    latitude: Optional[float] = Field(default=None, description="纬度")
    longitude: Optional[float] = Field(default=None, description="经度")
    rating: Optional[float] = Field(default=None, ge=0, le=5, description="综合评分 0~5")
    image_urls: list[str] = Field(default_factory=list, description="房间图片 URL 列表")
    prices: list[HotelPrice] = Field(default_factory=list, description="各平台价格列表")
    tags: list[str] = Field(default_factory=list, description="标签，如'近地铁'、'含早'")

    @property
    def min_price(self) -> Optional[float]:
        """所有平台中的最低价"""
        if not self.prices:
            return None
        return min(p.price for p in self.prices)

    @property
    def best_platform(self) -> Optional[Platform]:
        """最低价对应的平台"""
        if not self.prices:
            return None
        return min(self.prices, key=lambda p: p.price).platform


# ── 评分相关 ──────────────────────────────────────────────────────────────────


class ScoreWeights(BaseModel):
    """三维评分的权重配置"""

    price: float = Field(default=0.4, ge=0, le=1)
    review: float = Field(default=0.3, ge=0, le=1)
    visual: float = Field(default=0.3, ge=0, le=1)


class Score(BaseModel):
    """单家酒店的三维评分 + 综合分"""

    hotel_id: str
    price_score: float = Field(default=0.0, ge=0, le=100, description="价格维度评分 0~100")
    review_score: float = Field(default=0.0, ge=0, le=100, description="口碑维度评分 0~100")
    visual_score: float = Field(default=0.0, ge=0, le=100, description="视觉维度评分 0~100")
    final_score: float = Field(default=0.0, ge=0, le=100, description="加权综合分 0~100")

    def compute_final(self, weights: ScoreWeights | None = None) -> float:
        """根据权重计算综合分"""
        w = weights or ScoreWeights()
        self.final_score = round(
            self.price_score * w.price
            + self.review_score * w.review
            + self.visual_score * w.visual,
            2,
        )
        return self.final_score


# ── 推荐结果 ──────────────────────────────────────────────────────────────────


class ReviewSummary(BaseModel):
    """评价摘要"""

    pros: str = Field(default="", description="优点总结")
    cons: str = Field(default="", description="缺点总结")
    source_count: int = Field(default=0, description="参考评价数量")


class VisualAnalysis(BaseModel):
    """视觉分析结果"""

    style_tags: list[str] = Field(default_factory=list, description="风格标签，如'现代简约'")
    cleanliness: Optional[float] = Field(default=None, ge=0, le=10, description="整洁度 0~10")
    match_score: Optional[float] = Field(
        default=None, ge=0, le=100, description="与用户偏好的匹配度"
    )
    description: str = Field(default="", description="Vision LLM 生成的描述")


class Recommendation(BaseModel):
    """单家酒店的完整推荐结果"""

    rank: int = Field(ge=0, description="排名序号，0 表示尚未排序")
    hotel: Hotel
    score: Score
    reason: str = Field(default="", description="推荐理由（LLM 生成）")
    matched_factors: dict[str, list[str]] = Field(
        default_factory=lambda: {"current_query": [], "user_profile": [], "default": []}
    )
    review_summary: Optional[ReviewSummary] = None
    visual_analysis: Optional[VisualAnalysis] = None


# ── 搜索查询 ──────────────────────────────────────────────────────────────────


class ParsedIntent(BaseModel):
    """意图解析后的结构化约束"""

    location: Optional[str] = Field(default=None, description="目标地点")
    check_in: Optional[str] = Field(default=None, description="入住日期")
    check_out: Optional[str] = Field(default=None, description="离店日期")
    nights: Optional[int] = Field(default=None, ge=1, description="入住晚数")
    budget_min: Optional[float] = Field(default=None, ge=0, description="预算下限")
    budget_max: Optional[float] = Field(default=None, ge=0, description="预算上限")
    guests: Optional[int] = Field(default=None, ge=1, description="入住人数")
    room_count: Optional[int] = Field(default=None, ge=1, description="房间数")
    style_preference: Optional[str] = Field(default=None, description="装修风格偏好")
    brand_preference: list[str] = Field(default_factory=list)
    location_preference: list[str] = Field(default_factory=list)
    facility_preference: list[str] = Field(default_factory=list)
    ota_preference: list[str] = Field(default_factory=list)
    negative_preference: list[str] = Field(default_factory=list)
    scenario: TravelScenario = Field(default=TravelScenario.UNKNOWN)
    extra_requirements: list[str] = Field(
        default_factory=list, description="其他要求，如'含早餐'、'近地铁'"
    )
    exclude_hourly_room: bool = Field(default=True, description="是否排除钟点房/休息房")
    price_mode: str = Field(default="overnight_only", description="价格模式")
    intent_kind: str = Field(default="hotel_search", description="意图类型")
    parse_source: str = Field(default="unknown", description="解析来源")
    date_source: str = Field(default="unknown", description="日期来源")

    @model_validator(mode="after")
    def _derive_checkout_from_nights(self) -> "ParsedIntent":
        """当存在入住日期和晚数时，自动推导离店日期。"""
        if self.check_in and self.nights and not self.check_out:
            try:
                day = datetime.strptime(self.check_in, "%Y-%m-%d").date()
            except ValueError:
                return self
            self.check_out = (day + timedelta(days=self.nights)).isoformat()
        return self

    @property
    def is_complete(self) -> bool:
        """完整推荐条件：地点 + 入住日期 + 离店日期或晚数。"""
        return self.can_run_full_recommendation

    @property
    def can_search_candidates(self) -> bool:
        """候选搜索条件：地点存在。"""
        return bool(self.location)

    @property
    def can_run_full_recommendation(self) -> bool:
        """完整推荐条件：地点 + 入住日期 + 离店日期或晚数。"""
        return bool(self.location and self.check_in and (self.check_out or self.nights))

    @property
    def can_fetch_prices(self) -> bool:
        """价格查询条件：地点 + 完整入住/离店日期。"""
        return bool(self.location and self.check_in and self.check_out)

    def with_core_defaults(self) -> "ParsedIntent":
        """仅在核心字段完整后填充人数和房间数默认值。"""
        if not self.can_run_full_recommendation:
            return self
        updates = {}
        if self.guests is None:
            updates["guests"] = 2
        if self.room_count is None:
            updates["room_count"] = 1
        return self.model_copy(update=updates)


class ClarifyQuestion(BaseModel):
    """追问请求"""

    question: str = Field(description="追问内容")
    missing_fields: list[str] = Field(description="缺失的约束字段名")


class SearchQuery(BaseModel):
    """一次完整的搜索请求"""

    id: str = Field(description="请求唯一 ID")
    user_id: Optional[str] = Field(default=None)
    raw_text: str = Field(description="用户原始输入")
    parsed_intent: Optional[ParsedIntent] = None
    status: SearchStatus = Field(default=SearchStatus.PENDING)
    clarify_question: Optional[ClarifyQuestion] = None
    candidates: list[Hotel] = Field(default_factory=list, description="候选酒店列表")
    recommendations: list[Recommendation] = Field(default_factory=list, description="最终推荐")
    created_at: datetime = Field(default_factory=datetime.now)
