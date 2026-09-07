"""SQLAlchemy ORM 模型 — 对应 DEV_SPEC §5.4 ER 骨架

表结构：
  - users              用户信息
  - user_preferences   用户偏好
  - search_queries     搜索记录
  - hotels             酒店实体缓存
  - hotel_prices       酒店多平台价格
  - recommendations    推荐结果
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.libs.db.mysql_client import Base


# ── User ──────────────────────────────────────────────────────────────────────


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )

    queries: Mapped[list["SearchQueryModel"]] = relationship(back_populates="user")


class UserPreferenceModel(Base):
    __tablename__ = "user_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False)
    budget_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    budget_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    style_preference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    brand_preference: Mapped[list | None] = mapped_column(JSON, nullable=True)
    scenario: Mapped[str | None] = mapped_column(String(64), nullable=True)
    location_preference: Mapped[list | None] = mapped_column(JSON, nullable=True)
    facility_preference: Mapped[list | None] = mapped_column(JSON, nullable=True)
    ota_preference: Mapped[list | None] = mapped_column(JSON, nullable=True)
    negative_preference: Mapped[list | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="explicit")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (UniqueConstraint("user_id", name="uniq_user_id"),)


# ── SearchQuery ───────────────────────────────────────────────────────────────


class SearchQueryModel(Base):
    __tablename__ = "search_queries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    parsed_intent: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON string
    constraints: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON string
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )

    user: Mapped["UserModel | None"] = relationship(back_populates="queries")
    recommendations: Mapped[list["RecommendationModel"]] = relationship(
        back_populates="query"
    )

    __table_args__ = (Index("idx_user_created", "user_id", "created_at"),)


# ── Hotel ─────────────────────────────────────────────────────────────────────


class HotelModel(Base):
    __tablename__ = "hotels"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    address: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    city: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    star: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )

    prices: Mapped[list["HotelPriceModel"]] = relationship(back_populates="hotel")
    recommendations: Mapped[list["RecommendationModel"]] = relationship(
        back_populates="hotel"
    )

    __table_args__ = (Index("idx_city", "city"),)


class HotelPriceModel(Base):
    __tablename__ = "hotel_prices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hotel_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hotels.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(50), nullable=False)
    room_type: Mapped[str] = mapped_column(String(200), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )

    hotel: Mapped["HotelModel"] = relationship(back_populates="prices")

    __table_args__ = (Index("idx_hotel_platform", "hotel_id", "platform"),)


# ── Recommendation ────────────────────────────────────────────────────────────


class RecommendationModel(Base):
    __tablename__ = "recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("search_queries.id", ondelete="CASCADE"), nullable=False
    )
    hotel_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hotels.id", ondelete="CASCADE"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    final_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    price_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    review_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    visual_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )

    query: Mapped["SearchQueryModel"] = relationship(back_populates="recommendations")
    hotel: Mapped["HotelModel"] = relationship(back_populates="recommendations")

    __table_args__ = (Index("idx_query_rank", "query_id", "rank"),)


# ── Phase J 可重放快照与决策审计 ─────────────────────────────────────────────


class HotelReputationSnapshotModel(Base):
    __tablename__ = "hotel_reputation_snapshots"

    snapshot_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hotel_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    dynamic_reputation_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    reputation_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    trend: Mapped[str] = mapped_column(String(24), nullable=False, default="uncertain")
    dimension_scores: Mapped[dict] = mapped_column(JSON, nullable=False)
    active_risks: Mapped[list] = mapped_column(JSON, nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    formula_version: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (Index("idx_reputation_hotel_time", "hotel_uid", "snapshot_at"),)


class VisualAssessmentModel(Base):
    __tablename__ = "visual_assessments"

    assessment_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hotel_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    visual_quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    visual_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    claim_consistency: Mapped[float | None] = mapped_column(Float, nullable=True)
    dimension_scores: Mapped[dict] = mapped_column(JSON, nullable=False)
    scene_coverage: Mapped[list] = mapped_column(JSON, nullable=False)
    risk_flags: Mapped[list] = mapped_column(JSON, nullable=False)
    image_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    style_classification: Mapped[str] = mapped_column(
        String(48), nullable=False, default="uncertain"
    )
    model_version: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    config_version: Mapped[str] = mapped_column(String(64), nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (Index("idx_visual_hotel_time", "hotel_uid", "assessed_at"),)


class HotelQualitySnapshotModel(Base):
    __tablename__ = "hotel_quality_snapshots"

    snapshot_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hotel_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    hotel_quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reputation_snapshot_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    visual_assessment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    formula_version: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (Index("idx_quality_hotel_time", "hotel_uid", "snapshot_at"),)


class RecommendationDecisionModel(Base):
    __tablename__ = "recommendation_decisions"

    decision_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hotel_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    user_id_hash: Mapped[str | None] = mapped_column(String(32), nullable=True)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    slot_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scores: Mapped[dict] = mapped_column(JSON, nullable=False)
    confidence_components: Mapped[dict] = mapped_column(JSON, nullable=False)
    data_gaps: Mapped[list] = mapped_column(JSON, nullable=False)
    risk_flags: Mapped[list] = mapped_column(JSON, nullable=False)
    degradation_reasons: Mapped[list] = mapped_column(JSON, nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    versions: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        Index("idx_decision_request_rank", "request_id", "rank"),
        Index("idx_decision_hotel_time", "hotel_uid", "created_at"),
    )


class OutboundLinkModel(Base):
    __tablename__ = "hotel_outbound_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hotel_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    link_type: Mapped[str] = mapped_column(String(32), nullable=False, default="hotel_detail")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    verified_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (UniqueConstraint("hotel_uid", "platform", "url", name="uniq_hotel_link"),)


class RecommendationFeedbackModel(Base):
    __tablename__ = "recommendation_feedback"

    feedback_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    decision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (Index("idx_feedback_decision_time", "decision_id", "created_at"),)
