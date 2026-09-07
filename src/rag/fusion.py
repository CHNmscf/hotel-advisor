"""RRF 融合模块 — Reciprocal Rank Fusion

Phase G 新增：将稠密检索和稀疏检索的两路候选按 RRF 公式融合，
产生统一排名。

公式：rrf_score(d) = Σ 1 / (k + rank_i(d))
默认 k=60（原论文推荐值）

参考文献：
    Cormack, Clarke, Buettcher (2009)
    "Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning Methods"
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# ── 默认 RRF 常数 ─────────────────────────────────────────────────────────────

DEFAULT_RRF_K = 60


def rrf_fuse(
    dense_results: list[dict],
    sparse_results: list[dict],
    *,
    k: int = DEFAULT_RRF_K,
    top_k: int = 20,
) -> list[dict]:
    """RRF 融合两路检索结果

    Args:
        dense_results: 稠密检索结果，每条需有 "id" 字段
        sparse_results: 稀疏检索结果，每条需有 "id" 字段
        k: RRF 常数，默认 60
        top_k: 融合后返回的最大数量

    Returns:
        融合后的结果列表，按 rrf_score 降序排列，每条包含：
        {
            "id": str,
            "text": str,
            "metadata": dict,
            "dense_rank": int | None,
            "sparse_rank": int | None,
            "dense_score": float | None,
            "sparse_score": float | None,
            "rrf_score": float,
            "distance": float | None,
        }
    """
    # 构建文档注册表：id -> 文档数据
    doc_registry: dict[str, dict[str, Any]] = {}
    rrf_scores: dict[str, float] = {}

    # 处理稠密检索结果
    for rank, doc in enumerate(dense_results, start=1):
        doc_id = doc.get("id") or _make_doc_id(doc)
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (k + rank)

        if doc_id not in doc_registry:
            doc_registry[doc_id] = {
                "id": doc_id,
                "text": doc.get("text", ""),
                "metadata": doc.get("metadata", {}),
                "dense_rank": rank,
                "dense_score": doc.get("distance"),
                "sparse_rank": None,
                "sparse_score": None,
                "distance": doc.get("distance"),
            }
        else:
            doc_registry[doc_id]["dense_rank"] = rank
            doc_registry[doc_id]["dense_score"] = doc.get("distance")

    # 处理稀疏检索结果
    for rank, doc in enumerate(sparse_results, start=1):
        doc_id = doc.get("id") or _make_doc_id(doc)
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (k + rank)

        if doc_id not in doc_registry:
            doc_registry[doc_id] = {
                "id": doc_id,
                "text": doc.get("text", ""),
                "metadata": doc.get("metadata", {}),
                "dense_rank": None,
                "dense_score": None,
                "sparse_rank": rank,
                "sparse_score": doc.get("sparse_score"),
                "distance": None,
            }
        else:
            doc_registry[doc_id]["sparse_rank"] = rank
            doc_registry[doc_id]["sparse_score"] = doc.get("sparse_score")

    # 按 RRF 得分排序
    sorted_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)

    results: list[dict] = []
    for doc_id in sorted_ids[:top_k]:
        entry = doc_registry[doc_id].copy()
        entry["rrf_score"] = rrf_scores[doc_id]
        results.append(entry)

    return results


def _make_doc_id(doc: dict) -> str:
    """为缺少 id 的文档生成稳定标识"""
    import hashlib
    text = doc.get("text", "")
    collection = doc.get("metadata", {}).get("collection", "")
    raw = f"{collection}:{text[:200]}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]
