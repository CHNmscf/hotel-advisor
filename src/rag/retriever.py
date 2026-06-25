"""ChromaDB 检索封装 — 语义检索 + metadata 过滤 + 混合检索 (Phase G)"""

from __future__ import annotations

import logging
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from src.core.observability import record_event
from src.core.settings import PROJECT_ROOT, get_settings
from src.rag.bm25 import build_bm25_index_from_chroma
from src.rag.embedder import QwenEmbedder
from src.rag.fusion import rrf_fuse
from src.rag.permissions import ensure_rag_metadata_defaults

logger = logging.getLogger(__name__)


class ChromaRetriever:
    """ChromaDB 向量检索器"""

    def __init__(
        self,
        collection_name: str = "hotel_reviews",
        embedder: QwenEmbedder | None = None,
    ) -> None:
        self._collection_name = collection_name
        self._embedder = embedder or QwenEmbedder()
        self._client: chromadb.ClientAPI | None = None
        self._collection: Any = None

    def _get_client(self) -> chromadb.ClientAPI:
        if self._client is None:
            cfg = get_settings().rag
            persist_path = str(PROJECT_ROOT / cfg.persist_path)
            self._client = chromadb.PersistentClient(
                path=persist_path,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
        return self._client

    def _get_collection(self):
        if self._collection is None:
            client = self._get_client()
            self._collection = client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection

    async def query(
        self,
        query_text: str,
        *,
        top_k: int | None = None,
        where: dict | None = None,
    ) -> list[dict]:
        """语义检索

        Args:
            query_text: 查询文本
            top_k: 返回结果数量
            where: ChromaDB metadata 过滤条件

        Returns:
            [{"text": "...", "metadata": {...}, "distance": float}, ...]
        """
        if top_k is None:
            top_k = get_settings().rag.top_k

        # 向量化查询文本
        query_embedding = await self._embedder.embed_text(query_text)
        if not query_embedding:
            logger.warning("Failed to embed query text")
            return []

        collection = self._get_collection()

        kwargs: dict[str, Any] = {
            "query_embeddings": [query_embedding],
            "n_results": top_k,
        }
        if where:
            kwargs["where"] = where

        results = collection.query(**kwargs)

        # 组装返回
        docs: list[dict] = []
        if results and results.get("documents"):
            documents = results["documents"][0]
            metadatas = results["metadatas"][0] if results.get("metadatas") else [{}] * len(documents)
            distances = results["distances"][0] if results.get("distances") else [0.0] * len(documents)

            for doc, meta, dist in zip(documents, metadatas, distances):
                docs.append({"text": doc, "metadata": meta, "distance": dist})

        record_event(
            component="rag",
            operation="dense_query",
            status="ok" if docs else "degraded",
            summary="Dense vector retrieval completed",
            fallback_reason=None if docs else "dense_empty",
            metrics={"collection": self._collection_name, "hit_count": len(docs), "top_k": top_k},
        )
        return docs

    async def hybrid_query(
        self,
        query_text: str,
        *,
        dense_top_k: int = 20,
        sparse_top_k: int = 20,
        fusion_top_k: int = 20,
        where: dict | None = None,
    ) -> list[dict]:
        """混合检索：稠密 + BM25 稀疏 + RRF 融合

        Phase G 新增。集合内混合召回，不做 Reranker（Reranker 在跨集合合并后统一执行）。

        降级策略：
            - BM25 失败 → 纯稠密检索
            - Embedding 失败 → 纯 BM25 检索
            - 两路都失败 → 返回空列表

        Args:
            query_text: 查询文本
            dense_top_k: 稠密检索召回数
            sparse_top_k: 稀疏检索召回数
            fusion_top_k: RRF 融合后保留数
            where: ChromaDB metadata 过滤条件

        Returns:
            融合后的文档列表，含 rrf_score / dense_rank / sparse_rank 等字段
        """
        dense_results: list[dict] = []
        sparse_results: list[dict] = []

        # ── 稠密路：Embedding + ChromaDB cosine ──
        try:
            query_embedding = await self._embedder.embed_text(query_text)
            if query_embedding:
                collection = self._get_collection()
                kwargs: dict[str, Any] = {
                    "query_embeddings": [query_embedding],
                    "n_results": dense_top_k,
                    "include": ["documents", "metadatas", "distances"],
                }
                if where:
                    kwargs["where"] = where

                results = collection.query(**kwargs)

                if results and results.get("documents"):
                    documents = results["documents"][0]
                    metadatas = results["metadatas"][0] if results.get("metadatas") else [{}] * len(documents)
                    distances = results["distances"][0] if results.get("distances") else [0.0] * len(documents)
                    ids = results["ids"][0] if results.get("ids") else ["" for _ in documents]

                    for i, (doc, meta, dist, doc_id) in enumerate(zip(documents, metadatas, distances, ids)):
                        dense_results.append({
                            "id": doc_id,
                            "text": doc,
                            "metadata": meta,
                            "distance": dist,
                            "dense_rank": i + 1,
                        })
        except Exception as e:
            logger.warning("Dense retrieval failed for collection '%s': %s", self._collection_name, e)

        # ── 稀疏路：BM25 ──
        try:
            bm25_index = build_bm25_index_from_chroma(self._collection_name)
            if not bm25_index.is_empty:
                sparse_results = bm25_index.query(
                    query_text,
                    top_k=sparse_top_k,
                    where=where,
                )
        except Exception as e:
            logger.warning("BM25 retrieval failed for collection '%s': %s", self._collection_name, e)

        # ── 融合 ──
        if dense_results and sparse_results:
            # 两路都有结果：RRF 融合
            fused = rrf_fuse(dense_results, sparse_results, top_k=fusion_top_k)
            record_event(
                component="rag",
                operation="hybrid_query",
                summary="Hybrid retrieval fused dense and sparse results",
                metrics={
                    "collection": self._collection_name,
                    "dense_hits": len(dense_results),
                    "sparse_hits": len(sparse_results),
                    "hit_count": len(fused),
                    "top_k": fusion_top_k,
                },
            )
            return fused
        elif dense_results:
            # 仅稠密路（BM25 失败降级）
            logger.info("BM25 empty/failed, using dense-only for '%s'", self._collection_name)
            for doc in dense_results:
                doc["rrf_score"] = 1.0 / (60 + doc.get("dense_rank", 1))
                doc["sparse_rank"] = None
                doc["sparse_score"] = None
            record_event(
                component="rag",
                operation="hybrid_query",
                status="degraded",
                summary="Hybrid retrieval fell back to dense-only",
                fallback_reason="bm25_empty_or_failed",
                metrics={
                    "collection": self._collection_name,
                    "dense_hits": len(dense_results),
                    "sparse_hits": len(sparse_results),
                    "hit_count": len(dense_results[:fusion_top_k]),
                },
            )
            return dense_results[:fusion_top_k]
        elif sparse_results:
            # 仅稀疏路（Embedding 失败降级）
            logger.info("Dense empty/failed, using sparse-only for '%s'", self._collection_name)
            for doc in sparse_results:
                doc["rrf_score"] = 1.0 / (60 + doc.get("sparse_rank", 1))
                doc["dense_rank"] = None
                doc["dense_score"] = None
                doc["distance"] = None
                doc.setdefault("metadata", {})
            record_event(
                component="rag",
                operation="hybrid_query",
                status="degraded",
                summary="Hybrid retrieval fell back to sparse-only",
                fallback_reason="dense_empty_or_failed",
                metrics={
                    "collection": self._collection_name,
                    "dense_hits": len(dense_results),
                    "sparse_hits": len(sparse_results),
                    "hit_count": len(sparse_results[:fusion_top_k]),
                },
            )
            return sparse_results[:fusion_top_k]
        else:
            # 两路都失败
            logger.warning("Both dense and sparse retrieval failed for '%s'", self._collection_name)
            record_event(
                component="rag",
                operation="hybrid_query",
                status="error",
                summary="Hybrid retrieval returned no results",
                fallback_reason="dense_and_sparse_empty",
                metrics={"collection": self._collection_name, "hit_count": 0},
            )
            return []

    async def add_documents(
        self,
        texts: list[str],
        metadatas: list[dict] | None = None,
        ids: list[str] | None = None,
    ) -> None:
        """添加文档到向量库"""
        if not texts:
            return

        embeddings = await self._embedder.embed_texts(texts)
        if not embeddings:
            logger.warning("Failed to embed documents")
            return

        collection = self._get_collection()

        if ids is None:
            import uuid
            ids = [uuid.uuid4().hex[:12] for _ in texts]

        if metadatas is None:
            metadatas = [{}] * len(texts)
        metadatas = [ensure_rag_metadata_defaults(meta) for meta in metadatas]

        collection.add(
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
            ids=ids,
        )
        logger.info("Added %d documents to collection '%s'", len(texts), self._collection_name)
