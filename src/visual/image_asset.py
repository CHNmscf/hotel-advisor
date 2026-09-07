"""酒店图片资产与单图结构化分析模型。"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class HotelImageAsset(BaseModel):
    image_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    hotel_uid: str
    source_platform: str
    source_url: str
    source_decl: str = "由公开页面发现的酒店图片，仅用于酒店空间视觉分析"
    image_url: str
    content_hash: str
    perceptual_hash: str = ""
    collected_at: datetime = Field(default_factory=datetime.now)
    published_at: datetime | None = None
    scene_type: str = "unknown"
    room_type_hint: str | None = None
    is_official: bool = False
    is_user_generated: bool = False
    resolution: str | None = None
    watermark_ratio: float = Field(default=0.0, ge=0, le=1)
    people_ratio: float = Field(default=0.0, ge=0, le=1)
    identity_confidence: float = Field(default=1.0, ge=0, le=1)


class ImageAssessment(BaseModel):
    image_id: str
    scene_type: str = "unknown"
    visible_cleanliness: float | None = Field(default=None, ge=0, le=100)
    maintenance_newness: float | None = Field(default=None, ge=0, le=100)
    lighting_space: float | None = Field(default=None, ge=0, le=100)
    design_coherence: float | None = Field(default=None, ge=0, le=100)
    authenticity: float | None = Field(default=None, ge=0, le=100)
    scene_uniqueness: float | None = Field(default=None, ge=0, le=100)
    style_tags: list[str] = Field(default_factory=list)
    description: str = ""
    visible: bool = True
