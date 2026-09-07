"""RAG 检索评价 Skill — 从 ChromaDB 检索酒店相关评价

Phase G 升级：支持混合检索（稠密 + BM25 稀疏 + RRF 融合 + Reranker 精排）
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from src.core.observability import hash_identifier, record_event
from src.core.settings import get_settings
from src.pipeline.expiration import ExpirationManager, ExpirationStatus
from src.rag.permissions import build_rag_filter, filter_documents_by_metadata
from src.rag.retriever import ChromaRetriever
from src.skills.base_skill import BaseSkill, register_skill

logger = logging.getLogger(__name__)


@register_skill("rag_search_reviews")
class RAGSearchReviews(BaseSkill):
    """RAG 评价检索 Skill"""

    def __init__(self, retriever: ChromaRetriever | None = None) -> None:
        self._retriever = retriever

    @property
    def name(self) -> str:
        return "rag_search_reviews"

    @property
    def description(self) -> str:
        return "从 RAG 知识库中检索酒店评价与攻略信息"

    def _get_retriever(self, collection_name: str) -> ChromaRetriever:
        if self._retriever is not None:
            return self._retriever
        return ChromaRetriever(collection_name=collection_name)

    async def execute(
        self,
        *,
        hotel_name: str,
        city: str = "",
        top_k: int = 5,
        **kwargs: Any,
    ) -> list[dict]:
        """检索指定酒店的评价

        Phase H：优先查询证据集合（hotel_review_evidence / travel_guide_evidence），
        无结果时降级为原集合（hotel_reviews / travel_guides）。
        Phase G：优先使用混合检索链路（hybrid_query + 统一 rerank），
        配置关闭或异常时降级为原始单路稠密检索。

        Args:
            hotel_name: 酒店名称
            city: 城市（辅助过滤）
            top_k: 返回结果数量

        Returns:
            [{"text": "评价内容", "metadata": {...}, "distance": float, ...}, ...]
        """
        role = str(kwargs.get("role") or "user")
        rag_scope = kwargs.get("rag_scope")
        cfg = get_settings()
        evidence_cfg = getattr(cfg, "evidence_pipeline", None)
        evidence_enabled = getattr(evidence_cfg, "enabled", False) is True

        # Phase H：优先查询证据集合
        if evidence_enabled:
            try:
                results = await self._evidence_execute(
                    hotel_name=hotel_name,
                    city=city,
                    top_k=top_k,
                    role=role,
                    rag_scope=rag_scope,
                )
                if results:
                    record_event(
                        component="rag",
                        operation="evidence_search",
                        summary="Evidence collections returned results",
                        metrics={
                            "hotel_name_hash": hash_identifier(hotel_name),
                            "hit_count": len(results),
                            "top_k": top_k,
                        },
                    )
                    return results
                logger.info(
                    "Evidence collections returned no results for '%s', "
                    "falling back to original collections",
                    hotel_name,
                )
            except Exception as e:
                logger.warning(
                    "Evidence search failed, falling back to original: %s", e
                )
                record_event(
                    component="rag",
                    operation="evidence_search",
                    status="degraded",
                    summary="Evidence search fell back to original collections",
                    fallback_reason="evidence_search_exception",
                    error_type=e.__class__.__name__,
                    error_message=str(e),
                    metrics={"top_k": top_k},
                )

        hybrid_enabled = getattr(cfg, "rag_hybrid", None) and cfg.rag_hybrid.enabled

        if hybrid_enabled:
            try:
                return await self._hybrid_execute(
                    hotel_name=hotel_name,
                    city=city,
                    top_k=top_k,
                    role=role,
                    rag_scope=rag_scope,
                )
            except Exception as e:
                logger.warning("Hybrid search failed, falling back to dense-only: %s", e)
                record_event(
                    component="rag",
                    operation="review_hybrid_search",
                    status="degraded",
                    summary="Hybrid review search fell back to dense-only",
                    fallback_reason="hybrid_search_exception",
                    error_type=e.__class__.__name__,
                    error_message=str(e),
                    metrics={"top_k": top_k},
                )

        # 降级 / 未启用混合检索：原始单路稠密检索
        return await self._dense_execute(
            hotel_name=hotel_name,
            city=city,
            top_k=top_k,
            role=role,
            rag_scope=rag_scope,
        )

    async def _dense_execute(
        self,
        *,
        hotel_name: str,
        city: str = "",
        top_k: int = 5,
        role: str = "user",
        rag_scope: str | None = None,
    ) -> list[dict]:
        """原始单路稠密检索（Phase A~F 行为，完全保留）"""
        query = f"{hotel_name} {city} 住宿体验评价"
        where_filter = build_rag_filter(role=role, city=city, rag_scope=rag_scope)

        all_results: list[dict] = []

        for collection in ["hotel_reviews", "travel_guides"]:
            try:
                retriever = self._get_retriever(collection)
                results = await retriever.query(
                    query,
                    top_k=top_k,
                    where=where_filter,
                )
                for r in results:
                    r["metadata"]["collection"] = collection
                all_results.extend(results)
            except Exception as e:
                logger.warning("Failed to query collection '%s': %s", collection, e)

        # 按距离排序取 top_k
        all_results = filter_documents_by_metadata(all_results, where_filter)
        all_results.sort(key=lambda x: x.get("distance", float("inf")))
        return all_results[:top_k]

    async def _hybrid_execute(
        self,
        *,
        hotel_name: str,
        city: str = "",
        top_k: int = 5,
        role: str = "user",
        rag_scope: str | None = None,
    ) -> list[dict]:
        """Phase G 混合检索链路

        流程：
            1. 两个集合分别 hybrid_query（稠密 + BM25 + RRF）
            2. 合并两集合候选
            3. 统一 Reranker 精排
            4. 返回 Top K
        """
        from src.rag.reranker import QwenReranker

        cfg = get_settings()
        hybrid_cfg = cfg.rag_hybrid
        reranker_cfg = getattr(cfg, "reranker", None)

        query = f"{hotel_name} {city} 住宿体验评价"
        where_filter = build_rag_filter(role=role, city=city, rag_scope=rag_scope)

        # ── Step 1: 两集合分别 hybrid_query ──
        all_candidates: list[dict] = []

        for collection in ["hotel_reviews", "travel_guides"]:
            try:
                retriever = self._get_retriever(collection)
                results = await retriever.hybrid_query(
                    query,
                    dense_top_k=hybrid_cfg.dense_top_k,
                    sparse_top_k=hybrid_cfg.sparse_top_k,
                    fusion_top_k=hybrid_cfg.fusion_top_k,
                    where=where_filter,
                )
                for r in results:
                    r.setdefault("metadata", {})
                    r["metadata"]["collection"] = collection
                all_candidates.extend(results)
            except Exception as e:
                logger.warning(
                    "Hybrid query failed for collection '%s': %s", collection, e
                )

        if not all_candidates:
            logger.warning("No candidates from hybrid search, returning empty")
            raise RuntimeError("hybrid search returned no candidates")

        # ── Step 2: 去重（同一 id 保留 rrf_score 更高的） ──
        seen: dict[str, dict] = {}
        for doc in all_candidates:
            doc_id = doc.get("id", "")
            if doc_id not in seen or doc.get("rrf_score", 0) > seen[doc_id].get("rrf_score", 0):
                seen[doc_id] = doc
        unique_candidates = sorted(
            seen.values(), key=lambda x: x.get("rrf_score", 0), reverse=True
        )
        unique_candidates = filter_documents_by_metadata(unique_candidates, where_filter)
        if not unique_candidates:
            return []

        # ── Step 3: 统一 Reranker 精排 ──
        reranker_enabled = reranker_cfg and reranker_cfg.enabled if reranker_cfg else False

        if reranker_enabled:
            try:
                reranker = QwenReranker(
                    model=reranker_cfg.model,
                    fallback_to_rrf=reranker_cfg.fallback_to_rrf,
                )
                reranked = await reranker.rerank(
                    query=query,
                    documents=unique_candidates,
                    top_k=top_k,
                )
                return reranked
            except Exception as e:
                logger.warning("Reranker failed, using RRF order: %s", e)

        # ── Reranker 未启用或失败：按 RRF 排序取 Top K ──
        for doc in unique_candidates:
            doc.setdefault("rerank_score", doc.get("rrf_score", 0.0))
        return unique_candidates[:top_k]

    async def _evidence_execute(
        self,
        *,
        hotel_name: str,
        city: str = "",
        top_k: int = 5,
        role: str = "user",
        rag_scope: str | None = None,
    ) -> list[dict]:
        """Phase H 证据集合检索

        优先从 hotel_review_evidence / travel_guide_evidence 检索，
        支持 metadata 过滤（city）和 confidence / risk_flags 透传。

        流程：
            1. 两个证据集合分别 hybrid_query（如启用）或 dense query
            2. 合并候选
            3. 统一 Reranker 精排（如启用）
            4. 附加 review_confidence + risk_flags 到结果
            5. 返回 Top K
        """
        cfg = get_settings()
        hybrid_cfg = getattr(cfg, "rag_hybrid", None)
        hybrid_enabled = hybrid_cfg and hybrid_cfg.enabled
        evidence_cfg = cfg.evidence_pipeline.ingestion

        query = f"{hotel_name} {city} 住宿体验评价"

        evidence_collections = [
            evidence_cfg.collection_reviews,
            evidence_cfg.collection_guides,
        ]

        # 构建 metadata where 过滤（权限 + 城市级）
        where_filter = build_rag_filter(role=role, city=city, rag_scope=rag_scope)

        all_candidates: list[dict] = []

        for collection in evidence_collections:
            try:
                retriever = self._get_retriever(collection)

                if hybrid_enabled:
                    results = await retriever.hybrid_query(
                        query,
                        dense_top_k=hybrid_cfg.dense_top_k,
                        sparse_top_k=hybrid_cfg.sparse_top_k,
                        fusion_top_k=hybrid_cfg.fusion_top_k,
                        where=where_filter,
                    )
                else:
                    results = await retriever.query(
                        query, top_k=top_k * 2, where=where_filter
                    )

                for r in results:
                    r.setdefault("metadata", {})
                    r["metadata"]["collection"] = collection
                all_candidates.extend(results)
            except Exception as e:
                logger.warning(
                    "Evidence query failed for '%s': %s", collection, e
                )

        if not all_candidates:
            return []

        all_candidates = filter_documents_by_metadata(all_candidates, where_filter)
        if not all_candidates:
            return []

        all_candidates = self._filter_hard_expired_evidence(all_candidates)
        if not all_candidates:
            return []

        # 去重
        seen: dict[str, dict] = {}
        for doc in all_candidates:
            doc_id = doc.get("id", id(doc))
            score_key = "rrf_score" if hybrid_enabled else "distance"
            existing = seen.get(str(doc_id))
            if existing is None:
                seen[str(doc_id)] = doc
            elif hybrid_enabled and doc.get("rrf_score", 0) > existing.get("rrf_score", 0):
                seen[str(doc_id)] = doc

        unique = list(seen.values())

        # Reranker（如启用）
        reranker_cfg = getattr(cfg, "reranker", None)
        if reranker_cfg and reranker_cfg.enabled:
            try:
                from src.rag.reranker import QwenReranker

                reranker = QwenReranker(
                    model=reranker_cfg.model,
                    fallback_to_rrf=reranker_cfg.fallback_to_rrf,
                )
                # Phase H: rerank_top_k=8, final_top_k=5
                rerank_k = max(top_k, 8)
                unique = await reranker.rerank(
                    query=query, documents=unique, top_k=rerank_k
                )
            except Exception as e:
                logger.warning("Reranker failed on evidence: %s", e)

        # 排序并取 top_k
        if hybrid_enabled:
            unique.sort(
                key=lambda x: x.get("rerank_score", x.get("rrf_score", 0)),
                reverse=True,
            )
        else:
            unique.sort(key=lambda x: x.get("distance", float("inf")))

        final = unique[:top_k]

        # 附加 review_confidence + risk_flags 信息
        review_confidence = self._compute_review_confidence_from_metadata(unique)
        aggregate_risk_flags = self._collect_risk_flags(unique)
        for doc in final:
            meta = doc.get("metadata", {})
            doc["confidence"] = meta.get("confidence", 0.0)
            doc["risk_flags"] = self._parse_risk_flags(meta.get("risk_flags", ""))
            doc["review_confidence"] = review_confidence
            doc["aggregate_risk_flags"] = aggregate_risk_flags

        return final

    @staticmethod
    def _parse_risk_flags(raw: Any) -> list[str]:
        """将 metadata 中的风险标签统一为 list[str]。"""
        if raw is None:
            return []
        if isinstance(raw, list):
            return [str(flag) for flag in raw if str(flag)]
        if isinstance(raw, str):
            return [flag.strip() for flag in raw.split(",") if flag.strip()]
        return [str(raw)]

    @classmethod
    def _collect_risk_flags(cls, documents: list[dict]) -> list[str]:
        """汇总候选证据中的风险标签。"""
        flags: set[str] = set()
        for doc in documents:
            meta = doc.get("metadata", {})
            flags.update(cls._parse_risk_flags(meta.get("risk_flags", "")))
        return sorted(flags)

    @staticmethod
    def _parse_iso_datetime(raw: Any) -> datetime | None:
        if not raw:
            return None
        try:
            return datetime.fromisoformat(str(raw))
        except ValueError:
            return None

    @classmethod
    def _compute_review_confidence_from_metadata(cls, documents: list[dict]) -> float:
        """按 Phase H 五因子思想，从检索 metadata 聚合酒店级置信度。

        在线阶段不重建完整 EvidenceCard，避免改变 Review Agent 调用面。
        """
        if not documents:
            return 0.0

        metas = [doc.get("metadata", {}) for doc in documents]
        confidences = [
            float(meta.get("confidence", 0.0) or 0.0)
            for meta in metas
        ]
        top_conf = sorted(confidences, reverse=True)[:10]
        avg_top_conf = sum(top_conf) / len(top_conf) if top_conf else 0.0

        count = len(metas)
        if count < 3:
            count_score = 0.2
        elif count < 8:
            count_score = 0.5
        elif count < 20:
            count_score = 0.8
        else:
            count_score = 1.0

        platforms = {
            str(meta.get("source_platform", ""))
            for meta in metas
            if meta.get("source_platform")
        }
        platform_count = len(platforms)
        if platform_count <= 1:
            diversity_score = 0.3
        elif platform_count == 2:
            diversity_score = 0.6
        elif platform_count == 3:
            diversity_score = 0.8
        else:
            diversity_score = 1.0

        now = datetime.now()
        recent_count = 0
        for meta in metas:
            collected_at = cls._parse_iso_datetime(meta.get("collected_at"))
            if collected_at and now - collected_at <= timedelta(days=365):
                recent_count += 1
        recency_score = min(1.0, (recent_count / count) * 1.2) if count else 0.0

        spam_count = sum(
            1
            for meta in metas
            if "suspected_template" in cls._parse_risk_flags(meta.get("risk_flags", ""))
        )
        anti_spam = 1.0 - (spam_count / count if count else 0.0)

        review_confidence = (
            0.35 * avg_top_conf
            + 0.20 * count_score
            + 0.15 * diversity_score
            + 0.15 * recency_score
            + 0.15 * anti_spam
        )
        return round(min(1.0, max(0.0, review_confidence)), 4)

    @staticmethod
    def _filter_hard_expired_evidence(documents: list[dict]) -> list[dict]:
        """过滤硬过期证据，软过期证据降低 confidence 后保留。"""
        manager = ExpirationManager()
        filtered: list[dict] = []

        for doc in documents:
            meta = doc.setdefault("metadata", {})
            status = manager.check_metadata_status(meta)

            if status == ExpirationStatus.HARD_EXPIRED:
                continue

            if status == ExpirationStatus.SOFT_EXPIRED:
                confidence = float(meta.get("confidence", 0.0) or 0.0)
                meta["confidence"] = round(confidence * manager._config.soft_decay_factor, 4)
                meta["expiration_status"] = ExpirationStatus.SOFT_EXPIRED.value
            else:
                meta["expiration_status"] = ExpirationStatus.FRESH.value

            filtered.append(doc)

        return filtered
