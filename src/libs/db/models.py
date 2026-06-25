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
