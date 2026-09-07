"""离线管线主入口 (Phase H)

串联全链路：查询生成 → 采集 → 提炼 → 清洗 → 去重 → 采样 → 打分 → 风险检测 → 入库 → 审计
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.core.settings import get_settings
from src.pipeline.audit_log import AuditLogger
from src.pipeline.batch_collector import BatchCollector, CollectorConfig
from src.pipeline.confidence import score_evidence_batch
from src.pipeline.dedup import DedupEngine
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.evidence_ingestion import EvidenceIngestion, EvidenceIngestionConfig
from src.pipeline.expiration import ExpirationManager
from src.pipeline.llm_extractor import ExtractorConfig, LLMExtractor
from src.pipeline.query_templates import (
    GeneratedQuery,
    QueryTemplateConfig,
    SeedHotel,
    generate_all_queries,
)
from src.pipeline.risk_flags import apply_evidence_flags, apply_hotel_flags
from src.pipeline.sampler import StratifiedSampler
from src.pipeline.text_cleaner import TextCleaner
from src.reputation.dimension_scorer import ReputationEngine
from src.reputation.evidence_repository import (
    EvidenceHistoryRepository,
    get_evidence_history_repository,
)
from src.reputation.snapshot_repository import (
    ReputationSnapshotRepository,
    get_reputation_repository,
)

logger = logging.getLogger(__name__)


def _resolve_project_path(path: str | Path) -> str:
    """将配置中的相对路径解析到项目根目录下。"""
    p = Path(path)
    if p.is_absolute():
        return str(p)
    from src.core.settings import PROJECT_ROOT

    return str(PROJECT_ROOT / p)


@dataclass
class OfflinePipelineConfig:
    """离线管线总配置"""

    seed_hotels_path: str = "./data/evidence/seed_hotels/"
    audit_log_path: str = "./data/evidence/audit_logs/"
    collector: CollectorConfig = field(default_factory=CollectorConfig)
    extractor: ExtractorConfig = field(default_factory=ExtractorConfig)
    ingestion: EvidenceIngestionConfig = field(default_factory=EvidenceIngestionConfig)
    enable_audit_shadow: bool = True
    prompt_version: str = "v1"


def offline_config_from_settings() -> OfflinePipelineConfig:
    """从 `config/settings.yaml` 构建离线管线配置。"""
    settings = get_settings().evidence_pipeline
    return OfflinePipelineConfig(
        seed_hotels_path=_resolve_project_path(settings.seed_hotels_path),
        audit_log_path=_resolve_project_path(settings.audit_log_path),
        collector=CollectorConfig(
            provider_concurrency=settings.collector.provider_concurrency,
            city_concurrency=settings.collector.city_concurrency,
            max_retry=settings.collector.max_retry,
            base_backoff_ms=settings.collector.base_backoff_ms,
            jitter=settings.collector.jitter,
            candidates_per_hotel=settings.collector.candidates_per_hotel,
        ),
        extractor=ExtractorConfig(
            model=settings.extractor.model,
            prompt_template=settings.extractor.prompt_template,
            max_retry=settings.extractor.max_retry,
            evidence_text_min=settings.extractor.evidence_text_min,
            evidence_text_max=settings.extractor.evidence_text_max,
        ),
        ingestion=EvidenceIngestionConfig(
            collection_reviews=settings.ingestion.collection_reviews,
            collection_guides=settings.ingestion.collection_guides,
            collection_audit=settings.ingestion.collection_audit,
            chunk_size=settings.ingestion.chunk_size,
            chunk_overlap=settings.ingestion.chunk_overlap,
            skip_chunk_below=settings.ingestion.skip_chunk_below,
        ),
    )


def load_seed_hotels(seed_path: str | Path) -> list[SeedHotel]:
    """从种子文件加载酒店列表

    支持 JSON 格式:
    [
      {"name": "全季酒店西湖店", "city": "杭州", "district": "西湖区"},
      ...
    ]
    """
    path = Path(seed_path)
    if not path.is_absolute():
        path = Path(_resolve_project_path(path))
    hotels: list[SeedHotel] = []

    if not path.exists():
        logger.warning("Seed path not found: %s", path)
        return hotels

    json_files = list(path.glob("*.json"))
    for jf in json_files:
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for item in data:
                    hotels.append(
                        SeedHotel(
                            name=item["name"],
                            city=item["city"],
                            district=item.get("district", ""),
                        )
                    )
        except Exception as e:
            logger.error("Failed to load seed file %s: %s", jf, e)

    logger.info("Loaded %d seed hotels from %s", len(hotels), path)
    return hotels


class OfflinePipeline:
    """离线证据管道编排器

    全链路：
    1. 加载种子酒店
    2. 生成搜索查询
    3. 批量采集
    4. LLM 提炼
    5. 文本清洗
    6. 三级去重
    7. 分层采样
    8. 置信度打分
    9. 风险标签检测
    10. 过期管理
    11. 入库 ChromaDB
    12. 审计日志
    """

    def __init__(
        self,
        search_engine: Any,  # BaseSearch 实例
        llm: Any,  # BaseLLM 实例
        config: OfflinePipelineConfig | None = None,
        reputation_repository: ReputationSnapshotRepository | None = None,
        evidence_history_repository: EvidenceHistoryRepository | None = None,
    ):
        self._config = config or OfflinePipelineConfig()
        self._search = search_engine
        self._llm = llm

        # 初始化各组件
        self._collector = BatchCollector(search_engine, self._config.collector)
        self._extractor = LLMExtractor(llm, self._config.extractor)
        self._cleaner = TextCleaner()
        self._dedup = DedupEngine()
        self._sampler = StratifiedSampler()
        self._expiration = ExpirationManager()
        self._ingestion = EvidenceIngestion(self._config.ingestion)
        self._audit = AuditLogger(self._config.audit_log_path)
        self._reputation_engine = ReputationEngine()
        self._reputation_repository = reputation_repository or get_reputation_repository()
        self._evidence_history_repository = (
            evidence_history_repository or get_evidence_history_repository()
        )

    # ── 断点续传：检查点管理 ──────────────────────────────────────────────

    def _checkpoint_path(self) -> Path:
        """断点文件路径（与审计日志同目录）"""
        return Path(self._config.audit_log_path) / "checkpoint.json"

    def _load_checkpoint(self) -> set[str]:
        """加载已完成的酒店 UID 集合"""
        cp = self._checkpoint_path()
        if cp.exists():
            try:
                data = json.loads(cp.read_text(encoding="utf-8"))
                done = set(data.get("completed_hotels", []))
                logger.info("Checkpoint loaded: %d hotels already done", len(done))
                return done
            except Exception as e:
                logger.warning("Failed to load checkpoint: %s", e)
        return set()

    def _save_checkpoint(self, completed: set[str], run_id: str) -> None:
        """保存断点"""
        cp = self._checkpoint_path()
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(
            json.dumps(
                {"run_id": run_id, "completed_hotels": sorted(completed)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def clear_checkpoint(self) -> None:
        """手动清除断点（全量重跑时使用）"""
        cp = self._checkpoint_path()
        if cp.exists():
            cp.unlink()
            logger.info("Checkpoint cleared")

    # ── 单酒店处理流水线 ──────────────────────────────────────────────────

    async def _process_hotel(
        self,
        hotel: SeedHotel,
        hotel_queries: list[GeneratedQuery],
        run_id: str,
    ) -> tuple[int, list[EvidenceCard], int, bool]:
        """处理单家酒店：采集 → 提炼 → 清洗 → 去重 → 采样 → 打分 → 风险 → 过期 → 入库

        Returns:
            (入库 chunk 数, 最终证据卡列表, 原始提炼数, 是否可标记完成)
        """
        hotel_uid = EvidenceCard.generate_hotel_uid(hotel.name, hotel.city)

        # 采集
        search_results = await self._collector.collect_for_hotel(hotel_queries)
        logger.info(
            "  [collect] %d results for '%s'",
            len(search_results),
            hotel.name,
        )
        if not search_results:
            return 0, [], 0, True  # 搜索无结果，无需重试，可标记完成

        # LLM 提炼
        extraction = await self._extractor.extract(
            hotel_name=hotel.name,
            city=hotel.city,
            district=hotel.district,
            hotel_uid=hotel_uid,
            search_results=search_results,
            run_id=run_id,
        )
        for card in extraction.evidence_cards:
            card.prompt_version = self._config.prompt_version

        cards = extraction.evidence_cards
        raw_evidence_count = len(cards)
        if not cards:
            return 0, [], 0, False  # 搜索有结果但提炼为空（可能 LLM 失败），不标记完成

        # 清洗 → 去重 → 采样 → 打分 → 风险 → 过期
        cards = self._cleaner.clean_batch(cards)
        cards = self._dedup.deduplicate(cards)
        cards = self._sampler.sample_batch(cards)
        cards = score_evidence_batch(cards)
        cards = apply_evidence_flags(cards)
        cards = apply_hotel_flags(cards)
        cards = self._expiration.apply_expiration(cards, remove_hard_expired=True)

        if not cards:
            return 0, [], raw_evidence_count, False  # 清洗后为空，不标记完成

        # 立即入库
        chunk_count = await self._ingestion.ingest_evidence(cards)
        if self._config.enable_audit_shadow:
            await self._ingestion.ingest_audit_shadow(cards)

        # 审计日志
        for card in cards:
            self._audit.log(
                evidence_id=card.evidence_id,
                hotel_uid=card.hotel_uid,
                hotel_name=card.hotel_name,
                city=card.city,
                provider=card.source_platform,
                query_template="batch",
                source_url=card.source_url,
                prompt_version=card.prompt_version or "v1",
            )

        self._evidence_history_repository.save_many(cards)
        historical_cards = self._evidence_history_repository.for_hotel(hotel_uid)
        previous = self._reputation_repository.get_latest(hotel_uid)
        reputation_snapshot = self._reputation_engine.build_snapshot(
            hotel_uid,
            historical_cards,
            previous=previous,
        )
        self._reputation_repository.save(reputation_snapshot)

        logger.info(
            "  [done] '%s': %d evidence → %d chunks ingested",
            hotel.name,
            len(cards),
            chunk_count,
        )
        return chunk_count, cards, raw_evidence_count, True  # 成功入库，标记完成

    # ── 主入口 ────────────────────────────────────────────────────────────

    async def run(
        self,
        seed_hotels: list[SeedHotel] | None = None,
        *,
        resume: bool = True,
    ) -> dict[str, Any]:
        """执行完整的离线管道（支持断点续传）

        Args:
            seed_hotels: 种子酒店列表，None 则从配置路径加载
            resume: 是否启用断点续传（跳过已完成的酒店）

        Returns:
            运行统计报告
        """
        run_id = self._audit.new_run()
        logger.info("=== Offline pipeline started (run_id=%s) ===", run_id)

        # 1. 加载种子酒店
        hotels = seed_hotels or load_seed_hotels(self._config.seed_hotels_path)
        if not hotels:
            logger.warning("No seed hotels found, aborting pipeline")
            return {"run_id": run_id, "status": "aborted", "reason": "no_seed_hotels"}

        # 2. 生成搜索查询
        districts_by_city: dict[str, list[str]] = {}
        for h in hotels:
            if h.district:
                districts_by_city.setdefault(h.city, [])
                if h.district not in districts_by_city[h.city]:
                    districts_by_city[h.city].append(h.district)

        queries = generate_all_queries(hotels, districts_by_city, QueryTemplateConfig())
        logger.info("Step 2: Generated %d queries", len(queries))

        # 3. 断点续传：加载已完成酒店
        completed = self._load_checkpoint() if resume else set()

        # 4. 逐家酒店处理 + 即时入库
        total_chunks = 0
        total_evidence = 0
        raw_evidence = 0
        reputation_snapshots = 0
        skipped = 0
        failed_hotels: list[str] = []

        for i, hotel in enumerate(hotels, 1):
            hotel_uid = EvidenceCard.generate_hotel_uid(hotel.name, hotel.city)

            if hotel_uid in completed:
                logger.info(
                    "[%d/%d] SKIP '%s' (already completed)",
                    i,
                    len(hotels),
                    hotel.name,
                )
                skipped += 1
                continue

            hotel_queries = [q for q in queries if q.hotel_name == hotel.name]
            if not hotel_queries:
                continue

            logger.info(
                "[%d/%d] Processing '%s' (%d queries)...",
                i,
                len(hotels),
                hotel.name,
                len(hotel_queries),
            )

            try:
                chunks, cards, raw_count, can_checkpoint = await self._process_hotel(
                    hotel,
                    hotel_queries,
                    run_id,
                )
                total_chunks += chunks
                total_evidence += len(cards)
                raw_evidence += raw_count
                if cards:
                    reputation_snapshots += 1

                # 只有成功入库或确认无数据时才标记完成
                if can_checkpoint:
                    completed.add(hotel_uid)
                    self._save_checkpoint(completed, run_id)
                else:
                    logger.warning(
                        "[%d/%d] '%s': no evidence produced, will retry next run",
                        i,
                        len(hotels),
                        hotel.name,
                    )

            except Exception as e:
                logger.error(
                    "[%d/%d] FAILED '%s': %s",
                    i,
                    len(hotels),
                    hotel.name,
                    e,
                )
                failed_hotels.append(hotel.name)
                # 保存断点，跳过失败的酒店继续处理下一家
                continue

        # 5. 刷新审计日志
        audit_entries = self._audit.entry_count
        self._audit.flush()
        logger.info("Audit log flushed (%d entries)", audit_entries)

        # 6. 汇总报告
        report = {
            "run_id": run_id,
            "status": "completed",
            "seed_hotels": len(hotels),
            "processed": len(hotels) - skipped - len(failed_hotels),
            "skipped_checkpoint": skipped,
            "failed": failed_hotels,
            "queries_generated": len(queries),
            "total_evidence": total_evidence,
            "raw_evidence": raw_evidence,
            "reputation_snapshots": reputation_snapshots,
            "chunks_ingested": total_chunks,
            "audit_entries": audit_entries,
            "collector_stats": self._collector.stats,
            "cleaner_stats": self._cleaner.stats,
            "dedup_stats": self._dedup.stats,
            "ingestion_stats": self._ingestion.stats,
            "manual_queue_size": len(self._extractor.manual_queue),
        }

        logger.info("=== Offline pipeline completed (run_id=%s) ===", run_id)
        logger.info("Report: %s", json.dumps(report, ensure_ascii=False, indent=2))

        return report
