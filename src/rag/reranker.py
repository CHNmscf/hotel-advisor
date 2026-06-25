"""Reranker 精排模块 — 交叉编码器重排序

Phase G 新增：对 RRF 融合后的候选文档进行精排，
利用交叉编码器对 (query, document) 做深度语义相关性评分。

优先方案：DashScope gte-rerank API（与现有 LLM 生态一致）
降级策略：Reranker 失败时返回 RRF 原始排名（fallback_to_rrf=true）
"""

from __future__ import annotations

import logging
from typing import Any

from src.core.observability import record_event

logger = logging.getLogger(__name__)


class QwenReranker:
    """通义千问 Reranker 封装

    调用 DashScope 的文本排序 API 对候选文档重排序。
    失败时降级为直接返回原始结果的 Top K。
    """

    def __init__(
        self,
        model: str = "gte-rerank",
        fallback_to_rrf: bool = True,
    ) -> None:
        self._model = model
        self._fallback_to_rrf = fallback_to_rrf

    async def rerank(
        self,
        query: str,
        documents: list[dict],
        *,
        top_k: int = 5,
    ) -> list[dict]:
        """对候选文档进行重排序

        Args:
            query: 查询文本
            documents: 候选文档列表，每条需有 "text" 字段
            top_k: 返回最终结果数量

        Returns:
            重排序后的文档列表，每条增加 "rerank_score" 字段
        """
        if not documents:
            return []

        if len(documents) <= top_k:
            # 候选不足 top_k，无需排序
            for doc in documents:
                doc["rerank_score"] = doc.get("rrf_score", 0.0)
            return documents

        try:
            reranked = await self._call_dashscope_rerank(query, documents, top_k)
            record_event(
                component="rag",
                operation="rerank",
                summary="Reranker completed",
                metrics={
                    "candidate_count": len(documents),
                    "hit_count": len(reranked),
                    "top_k": top_k,
                    "model": self._model,
                    "score_max": max((doc.get("rerank_score", 0.0) for doc in reranked), default=0.0),
                    "score_min": min((doc.get("rerank_score", 0.0) for doc in reranked), default=0.0),
                },
            )
            return reranked
        except Exception as e:
            logger.warning("Reranker failed, falling back to RRF order: %s", e)
            if self._fallback_to_rrf:
                record_event(
                    component="rag",
                    operation="rerank",
                    status="degraded",
                    summary="Reranker fell back to RRF order",
                    fallback_reason="reranker_exception",
                    error_type=e.__class__.__name__,
                    error_message=str(e),
                    metrics={"candidate_count": len(documents), "top_k": top_k, "model": self._model},
                )
                return self._fallback(documents, top_k)
            raise

    async def _call_dashscope_rerank(
        self,
        query: str,
        documents: list[dict],
        top_k: int,
    ) -> list[dict]:
        """调用 DashScope Rerank API

        API 文档：https://help.aliyun.com/zh/model-studio/text-rerank-api
        """
        import os
        import httpx

        api_key = os.environ.get("DASHSCOPE_API_KEY", "")
        if not api_key:
            raise ValueError("DASHSCOPE_API_KEY not set, cannot call reranker")

        # 构建请求体
        doc_texts = [doc.get("text", "") for doc in documents]

        request_body: dict[str, Any] = {
            "model": self._model,
            "input": {
                "query": query,
                "documents": doc_texts,
            },
            "parameters": {
                "top_n": top_k,
                "return_documents": False,
            },
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
                json=request_body,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
            )
            resp.raise_for_status()
            data = resp.json()

        # 解析响应
        output = data.get("output", {})
        results_list = output.get("results", [])

        if not results_list:
            logger.warning("Reranker returned empty results")
            return self._fallback(documents, top_k)

        # 按 rerank 分数构建返回结果
        reranked: list[dict] = []
        for item in results_list[:top_k]:
            idx = item.get("index", 0)
            score = item.get("relevance_score", 0.0)

            if 0 <= idx < len(documents):
                doc = documents[idx].copy()
                doc["rerank_score"] = score
                reranked.append(doc)

        # 按 rerank_score 降序排序
        reranked.sort(key=lambda x: x.get("rerank_score", 0.0), reverse=True)
        return reranked

    @staticmethod
    def _fallback(documents: list[dict], top_k: int) -> list[dict]:
        """降级：直接返回 RRF 排名前 top_k 的文档"""
        results = documents[:top_k]
        for doc in results:
            doc["rerank_score"] = doc.get("rrf_score", 0.0)
        return results
