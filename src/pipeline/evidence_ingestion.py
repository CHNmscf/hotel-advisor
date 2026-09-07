"""证据入库管线 (Phase H)

将清洗、打分后的 EvidenceCard 入库 ChromaDB。
- 短卡（<= skip_chunk_below 字符）不切分，整条入库
- 长文档使用 RecursiveCharacterTextSplitter 切分后入库
- 复用现有 ChromaRetriever.add_documents()

新增集合与原集合并存：
- hotel_review_evidence — 评价证据
- travel_guide_evidence — 攻略证据
- audit_shadow_corpus  — 审计影子样本
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from src.pipeline.evidence_card import EvidenceCard
from src.rag.retriever import ChromaRetriever

logger = logging.getLogger(__name__)


@dataclass
class EvidenceIngestionConfig:
    """证据入库配置"""

    collection_reviews: str = "hotel_review_evidence"
    collection_guides: str = "travel_guide_evidence"
    collection_audit: str = "audit_shadow_corpus"
    chunk_size: int = 380
    chunk_overlap: int = 60
    skip_chunk_below: int = 90  # 短于此字符数的证据卡不切分
    batch_size: int = 50  # 每批入库数量


class EvidenceIngestion:
    """证据入库管线"""

    def __init__(self, config: EvidenceIngestionConfig | None = None):
        self._config = config or EvidenceIngestionConfig()
        self._stats = {"total": 0, "ingested": 0, "chunks": 0, "failed": 0}

    def _should_chunk(self, text: str) -> bool:
        """判断是否需要切分"""
        return len(text) > self._config.skip_chunk_below

    def _split_evidence_text(self, text: str) -> list[str]:
        """按证据管道配置切分长文本。"""
        try:
            from langchain.text_splitter import RecursiveCharacterTextSplitter

            splitter = RecursiveCharacterTextSplitter(
                chunk_size=self._config.chunk_size,
                chunk_overlap=self._config.chunk_overlap,
                separators=["\n\n", "\n", "。", "！", "？", "；", "，", ".", " ", ""],
            )
            return splitter.split_text(text)
        except Exception:
            # langchain 不可用时的保守降级：固定窗口切分。
            chunks: list[str] = []
            step = max(1, self._config.chunk_size - self._config.chunk_overlap)
            for start in range(0, len(text), step):
                chunk = text[start : start + self._config.chunk_size]
                if chunk:
                    chunks.append(chunk)
            return chunks

    def _prepare_documents(
        self,
        cards: list[EvidenceCard],
    ) -> tuple[list[str], list[dict], list[str]]:
        """将证据卡列表转为 (texts, metadatas, ids) 三元组

        短证据卡整条入库，长文档切分后入库。
        """
        texts: list[str] = []
        metadatas: list[dict] = []
        ids: list[str] = []

        for card in cards:
            meta = card.to_chroma_metadata()

            if self._should_chunk(card.evidence_text):
                # 长文档切分
                chunks = self._split_evidence_text(card.evidence_text)
                for index, chunk in enumerate(chunks):
                    texts.append(chunk)
                    metadatas.append({**meta, "chunk_index": index})
                    ids.append(f"{card.evidence_id}_c{index}")
            else:
                # 短卡整条入库
                texts.append(card.evidence_text)
                metadatas.append(meta)
                ids.append(card.evidence_id)

        return texts, metadatas, ids

    async def ingest_evidence(
        self,
        cards: list[EvidenceCard],
        collection_name: str | None = None,
    ) -> int:
        """将证据卡入库 ChromaDB

        Args:
            cards: 待入库的证据卡列表
            collection_name: 目标集合名，默认使用 collection_reviews

        Returns:
            入库的 chunk 数量
        """
        if not cards:
            return 0

        col = collection_name or self._config.collection_reviews
        self._stats["total"] += len(cards)

        texts, metadatas, ids = self._prepare_documents(cards)
        if not texts:
            return 0

        retriever = ChromaRetriever(collection_name=col)

        # 分批入库
        total_ingested = 0
        batch_size = self._config.batch_size
        for i in range(0, len(texts), batch_size):
            batch_texts = texts[i : i + batch_size]
            batch_metas = metadatas[i : i + batch_size]
            batch_ids = ids[i : i + batch_size]

            try:
                await retriever.add_documents(
                    texts=batch_texts,
                    metadatas=batch_metas,
                    ids=batch_ids,
                )
                total_ingested += len(batch_texts)
            except Exception as e:
                logger.error(
                    "Failed to ingest batch %d~%d into '%s': %s",
                    i, i + len(batch_texts), col, e,
                )
                self._stats["failed"] += len(batch_texts)

        self._stats["ingested"] += len(cards)
        self._stats["chunks"] += total_ingested

        logger.info(
            "Evidence ingested: %d cards → %d chunks into '%s'",
            len(cards), total_ingested, col,
        )
        return total_ingested

    async def ingest_audit_shadow(
        self,
        cards: list[EvidenceCard],
    ) -> int:
        """将证据卡同时入库审计影子集合（用于调试与重跑）"""
        return await self.ingest_evidence(
            cards, collection_name=self._config.collection_audit,
        )

    @property
    def stats(self) -> dict[str, int]:
        """返回入库统计信息"""
        return dict(self._stats)

    def reset_stats(self) -> None:
        """重置统计信息"""
        self._stats = {"total": 0, "ingested": 0, "chunks": 0, "failed": 0}
