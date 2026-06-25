"""软/硬过期管理 (Phase H)

按 source_tier 和 collected_at 标记证据的过期状态：
- 软过期：降低权重但仍可参与检索
- 硬过期：从检索结果中排除
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Any

from src.core.types import SourceTier
from src.pipeline.evidence_card import EvidenceCard

logger = logging.getLogger(__name__)


class ExpirationStatus(str, Enum):
    """过期状态"""

    FRESH = "fresh"
    SOFT_EXPIRED = "soft_expired"
    HARD_EXPIRED = "hard_expired"


@dataclass
class ExpirationConfig:
    """过期配置（天数）"""

    # Search API 证据
    search_api_soft_days: int = 30
    search_api_hard_days: int = 90

    # 人工核验
    manual_soft_days: int = 60
    manual_hard_days: int = 180

    # 公开攻略
    guide_soft_days: int = 180
    guide_hard_days: int = 365

    # 用户上传
    upload_soft_days: int = 60
    upload_hard_days: int = 180

    # 授权数据
    licensed_soft_days: int = 365
    licensed_hard_days: int = 730

    # 软过期 confidence 衰减系数
    soft_decay_factor: float = 0.6


class ExpirationManager:
    """过期管理器"""

    def __init__(self, config: ExpirationConfig | None = None):
        self._config = config or ExpirationConfig()

    def _get_thresholds(self, source_tier: SourceTier) -> tuple[int, int]:
        """获取指定来源层级的软/硬过期天数"""
        cfg = self._config
        mapping = {
            SourceTier.SEARCH_API: (cfg.search_api_soft_days, cfg.search_api_hard_days),
            SourceTier.MANUAL_VERIFICATION: (cfg.manual_soft_days, cfg.manual_hard_days),
            SourceTier.PUBLIC_GUIDE: (cfg.guide_soft_days, cfg.guide_hard_days),
            SourceTier.USER_UPLOAD: (cfg.upload_soft_days, cfg.upload_hard_days),
            SourceTier.LICENSED: (cfg.licensed_soft_days, cfg.licensed_hard_days),
        }
        return mapping.get(source_tier, (90, 365))

    def check_status(
        self,
        card: EvidenceCard,
        now: datetime | None = None,
    ) -> ExpirationStatus:
        """检查单条证据的过期状态"""
        ref = now or datetime.now()
        soft_days, hard_days = self._get_thresholds(card.source_tier)
        age = ref - card.collected_at

        if age >= timedelta(days=hard_days):
            return ExpirationStatus.HARD_EXPIRED
        elif age >= timedelta(days=soft_days):
            return ExpirationStatus.SOFT_EXPIRED
        else:
            return ExpirationStatus.FRESH

    def check(
        self,
        card: EvidenceCard,
        now: datetime | None = None,
    ) -> ExpirationStatus:
        """兼容测试和旧调用方的短名称接口。"""
        return self.check_status(card, now)

    def check_metadata_status(
        self,
        metadata: dict[str, Any],
        now: datetime | None = None,
    ) -> ExpirationStatus:
        """基于 Chroma metadata 检查过期状态。

        在线检索阶段拿到的是 metadata 字典，而不是完整 EvidenceCard。
        这里只依赖 `source_tier` 和 `collected_at`，用于过滤硬过期证据。
        """
        source_tier_raw = metadata.get("source_tier", SourceTier.SEARCH_API.value)
        try:
            source_tier = SourceTier(source_tier_raw)
        except ValueError:
            source_tier = SourceTier.SEARCH_API

        collected_raw = metadata.get("collected_at")
        if not collected_raw:
            return ExpirationStatus.FRESH

        try:
            collected_at = datetime.fromisoformat(str(collected_raw))
        except ValueError:
            return ExpirationStatus.FRESH

        ref = now or datetime.now()
        soft_days, hard_days = self._get_thresholds(source_tier)
        age = ref - collected_at

        if age >= timedelta(days=hard_days):
            return ExpirationStatus.HARD_EXPIRED
        if age >= timedelta(days=soft_days):
            return ExpirationStatus.SOFT_EXPIRED
        return ExpirationStatus.FRESH

    def apply_expiration(
        self,
        cards: list[EvidenceCard],
        now: datetime | None = None,
        remove_hard_expired: bool = True,
    ) -> list[EvidenceCard]:
        """批量应用过期策略

        - 软过期：降低 confidence
        - 硬过期：从列表中移除（可选）

        Args:
            cards: 证据卡列表
            now: 参考时间
            remove_hard_expired: 是否移除硬过期证据

        Returns:
            处理后的证据卡列表
        """
        result: list[EvidenceCard] = []
        stats = {"fresh": 0, "soft_expired": 0, "hard_expired": 0}

        for card in cards:
            status = self.check_status(card, now)

            if status == ExpirationStatus.HARD_EXPIRED:
                stats["hard_expired"] += 1
                if not remove_hard_expired:
                    card.confidence = 0.0
                    result.append(card)
                continue

            if status == ExpirationStatus.SOFT_EXPIRED:
                stats["soft_expired"] += 1
                card.confidence *= self._config.soft_decay_factor
                card.confidence = round(card.confidence, 4)

            else:
                stats["fresh"] += 1

            result.append(card)

        logger.info(
            "Expiration applied: %d fresh, %d soft_expired, %d hard_expired (removed=%s)",
            stats["fresh"],
            stats["soft_expired"],
            stats["hard_expired"],
            remove_hard_expired,
        )
        return result
