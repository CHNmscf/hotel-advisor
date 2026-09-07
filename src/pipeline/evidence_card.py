"""EvidenceCard 数据模型 — 评价证据卡 (Phase H)

定义证据管道中的核心数据结构：EvidenceCard。
每条证据卡代表一条经过 LLM 提炼、清洗、打分后的酒店评价证据，
附带完整的来源追溯、置信度评分和风险标签。
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from src.core.types import EventTimePrecision, EvidenceDimension, EvidenceSentiment, SourceTier
from src.rag.permissions import ensure_rag_metadata_defaults


def _generate_evidence_id() -> str:
    """生成全局唯一的证据 ID"""
    return str(uuid.uuid4())


def _compute_canonical_hash(text: str) -> str:
    """计算规范化文本哈希，用于去重

    规范化步骤：去空白 → 全角转半角 → 小写 → SHA256 前 16 位
    """
    normalized = text.strip().lower()
    # 全角转半角
    result = []
    for char in normalized:
        code = ord(char)
        if 0xFF01 <= code <= 0xFF5E:
            result.append(chr(code - 0xFEE0))
        elif code == 0x3000:
            result.append(" ")
        else:
            result.append(char)
    normalized = "".join(result)
    # 去除所有空白
    normalized = "".join(normalized.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


class EvidenceCard(BaseModel):
    """评价证据卡 — 离线证据管道的核心数据实体

    每条证据卡代表从搜索结果中提炼出的一条酒店评价证据，
    包含完整的来源追溯信息、质量评估指标和风险标签。
    """

    # ── 标识字段 ──
    evidence_id: str = Field(
        default_factory=_generate_evidence_id,
        description="全局唯一 ID (UUID)",
    )
    hotel_uid: str = Field(
        description="酒店统一主键（名称+地址哈希）",
    )
    hotel_name: str = Field(description="酒店展示名称")
    hotel_address: str = Field(default="", description="酒店地址原文或标准化地址")
    city: str = Field(description="所在城市")
    district: str = Field(default="", description="所在商圈")

    # ── 来源追溯字段 ──
    source_tier: SourceTier = Field(
        description="证据来源层级",
    )
    source_platform: str = Field(
        description="来源平台标识，如 serpapi_google_search, tavily_search",
    )
    source_url: str = Field(
        description="来源链接（必填不可为空）",
        min_length=1,
    )
    source_decl: str = Field(
        default="由 Search API 公开摘要提炼，非 OTA 原始评论全文",
        description="来源性质声明",
    )
    search_archive_ref: str | None = Field(
        default=None,
        description="搜索供应商归档 ID 或内部归档引用",
    )

    # ── 证据内容字段 ──
    evidence_text: str = Field(
        description="证据正文，25~90 汉字摘要优先",
        min_length=1,
    )
    dimension: list[EvidenceDimension] = Field(
        default_factory=list,
        description="评价维度标签",
    )
    sentiment: EvidenceSentiment = Field(
        description="情绪极性",
    )
    is_summary: bool = Field(
        default=True,
        description="是否为摘要（true=LLM 总结, false=原文截取）",
    )
    language: str = Field(default="zh-CN", description="证据文本语言标识")

    # ── 时间字段 ──
    collected_at: datetime = Field(
        default_factory=datetime.now,
        description="采集时间",
    )
    review_time_hint: str | None = Field(
        default=None,
        description="评价时间提示，如'近90天'、'2025Q4'、'未知'",
    )
    event_time: datetime | None = Field(
        default=None,
        description="评价所描述事件的时间；不得用采集时间静默替代",
    )
    event_time_precision: EventTimePrecision = Field(
        default=EventTimePrecision.UNKNOWN,
        description="事件时间精度",
    )
    time_confidence: float = Field(default=0.2, ge=0.0, le=1.0)

    # ── 质量评估字段 ──
    sentiment_score: float = Field(default=0.0, ge=-1.0, le=1.0)
    severity: float = Field(default=0.5, ge=0.0, le=1.0)
    identity_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    anti_spam_score: float = Field(default=1.0, ge=0.0, le=1.0)
    confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="证据级置信度 0~1，六因子加权",
    )
    risk_flags: list[str] = Field(
        default_factory=list,
        description="风险标签集合",
    )

    # ── 去重字段 ──
    raw_hash: str = Field(
        default="",
        description="原始文本 SHA256 哈希（精确去重）",
    )
    canonical_hash: str = Field(
        default="",
        description="规范化文本哈希（规范化去重）",
    )

    # ── 审计字段 ──
    run_id: str | None = Field(
        default=None,
        description="采集批次 ID",
    )
    prompt_version: str | None = Field(
        default=None,
        description="提炼 Prompt 版本号",
    )
    operator_id: str | None = Field(
        default=None,
        description="人工操作员或审核员 ID",
    )

    @field_validator("source_url")
    @classmethod
    def _validate_source_url(cls, v: str) -> str:
        """来源链接不可为空（合规硬规则）"""
        if not v or not v.strip():
            raise ValueError("source_url 不可为空，合规要求所有证据必须可追溯")
        return v.strip()

    @model_validator(mode="after")
    def _validate_time_semantics(self) -> EvidenceCard:
        if self.event_time is None:
            self.event_time_precision = EventTimePrecision.UNKNOWN
            self.time_confidence = min(self.time_confidence, 0.3)
        if self.sentiment_score == 0.0:
            defaults = {
                EvidenceSentiment.POSITIVE: 0.6,
                EvidenceSentiment.NEGATIVE: -0.6,
                EvidenceSentiment.MIXED: 0.0,
                EvidenceSentiment.NEUTRAL: 0.0,
            }
            self.sentiment_score = defaults[self.sentiment]
        return self

    def compute_hashes(self) -> None:
        """计算 raw_hash 和 canonical_hash"""
        self.raw_hash = hashlib.sha256(
            self.evidence_text.encode("utf-8")
        ).hexdigest()[:16]
        self.canonical_hash = _compute_canonical_hash(self.evidence_text)

    def to_chroma_metadata(self) -> dict:
        """转换为 ChromaDB 存储所需的 metadata 字典

        ChromaDB metadata 仅支持 str/int/float/bool，
        需要将复杂类型序列化为字符串。
        """
        return ensure_rag_metadata_defaults({
            "evidence_id": self.evidence_id,
            "hotel_uid": self.hotel_uid,
            "hotel_id": self.hotel_uid,
            "hotel_name": self.hotel_name,
            "hotel_address": self.hotel_address,
            "city": self.city,
            "district": self.district,
            "source_type": "public_review",
            "rag_scope": "review",
            "source_tier": self.source_tier.value,
            "source_platform": self.source_platform,
            "source_url": self.source_url,
            "source_decl": self.source_decl,
            "search_archive_ref": self.search_archive_ref or "",
            "dimension": ",".join(d.value for d in self.dimension),
            "sentiment": self.sentiment.value,
            "sentiment_score": self.sentiment_score,
            "severity": self.severity,
            "identity_confidence": self.identity_confidence,
            "anti_spam_score": self.anti_spam_score,
            "is_summary": self.is_summary,
            "language": self.language,
            "confidence": self.confidence,
            "risk_flags": ",".join(self.risk_flags) if self.risk_flags else "",
            "canonical_hash": self.canonical_hash,
            "collected_at": self.collected_at.isoformat(),
            "review_time_hint": self.review_time_hint or "",
            "event_time": self.event_time.isoformat() if self.event_time else "",
            "event_time_precision": self.event_time_precision.value,
            "time_confidence": self.time_confidence,
            "run_id": self.run_id or "",
            "prompt_version": self.prompt_version or "",
            "operator_id": self.operator_id or "",
        })

    @classmethod
    def generate_hotel_uid(cls, hotel_name: str, city: str, address: str = "") -> str:
        """生成酒店统一主键（名称+城市+地址哈希）"""
        raw = f"{hotel_name}|{city}|{address}".strip().lower()
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]
