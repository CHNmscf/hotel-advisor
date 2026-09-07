"""混合检索全链路集成测试 (Phase G)

测试 RAGSearchReviews 的完整混合检索管线：
    hybrid_query (稠密 + BM25 + RRF) → 跨集合合并 → Reranker / RRF Top K

使用 mock 替代外部依赖（ChromaDB、DashScope），验证管线的数据流和降级策略。
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.skills.rag_search_reviews import RAGSearchReviews


# ── Fixtures ──────────────────────────────────────────────────────────────────


AUTH_META = {
    "status": "active",
    "visible_to_user": True,
    "visible_to_admin": True,
    "city": "南昌",
}


@pytest.fixture
def mock_settings_hybrid_enabled():
    """混合检索 + Reranker 启用的配置"""
    settings = MagicMock()
    settings.rag_hybrid.enabled = True
    settings.rag_hybrid.dense_top_k = 20
    settings.rag_hybrid.sparse_top_k = 20
    settings.rag_hybrid.fusion_top_k = 20
    settings.reranker.enabled = False  # 先测不开 reranker 的情况
    settings.reranker.model = "gte-rerank"
    settings.reranker.fallback_to_rrf = True
    settings.rag.top_k = 5
    return settings


@pytest.fixture
def mock_settings_hybrid_disabled():
    """混合检索关闭的配置"""
    settings = MagicMock()
    settings.rag_hybrid.enabled = False
    settings.rag.top_k = 5
    return settings


@pytest.fixture
def mock_hybrid_results_reviews():
    """hotel_reviews 集合的混合检索结果"""
    return [
        {
            "id": "rev1",
            "text": "南昌亚朵酒店非常干净，位置很好，靠近地铁站",
            "metadata": {**AUTH_META, "hotel_name": "南昌亚朵酒店"},
            "rrf_score": 0.033,
            "dense_rank": 1,
            "sparse_rank": 1,
        },
        {
            "id": "rev2",
            "text": "南昌红谷滩万达嘉华酒店五星级服务",
            "metadata": {**AUTH_META, "hotel_name": "万达嘉华酒店"},
            "rrf_score": 0.028,
            "dense_rank": 3,
            "sparse_rank": 2,
        },
        {
            "id": "rev3",
            "text": "南昌老城区汉庭酒店经济实惠",
            "metadata": {**AUTH_META, "hotel_name": "汉庭酒店"},
            "rrf_score": 0.025,
            "dense_rank": 2,
            "sparse_rank": 5,
        },
    ]


@pytest.fixture
def mock_hybrid_results_guides():
    """travel_guides 集合的混合检索结果"""
    return [
        {
            "id": "guide1",
            "text": "南昌旅游住宿推荐：亚朵酒店性价比最高",
            "metadata": {**AUTH_META, "type": "guide"},
            "rrf_score": 0.030,
            "dense_rank": 1,
            "sparse_rank": 2,
        },
        {
            "id": "guide2",
            "text": "江西南昌出差住宿攻略",
            "metadata": {**AUTH_META, "type": "guide"},
            "rrf_score": 0.022,
            "dense_rank": 2,
            "sparse_rank": 3,
        },
    ]


# ── 混合检索全链路测试 ────────────────────────────────────────────────────────


class TestHybridReviewSearchPipeline:
    """混合检索管线集成测试"""

    @pytest.mark.asyncio
    async def test_hybrid_pipeline_no_reranker(
        self,
        mock_settings_hybrid_enabled,
        mock_hybrid_results_reviews,
        mock_hybrid_results_guides,
    ):
        """混合检索（无 Reranker）：两集合 hybrid_query → 合并 → RRF Top K"""
        mock_retriever_reviews = MagicMock()
        mock_retriever_reviews.hybrid_query = AsyncMock(return_value=mock_hybrid_results_reviews)

        mock_retriever_guides = MagicMock()
        mock_retriever_guides.hybrid_query = AsyncMock(return_value=mock_hybrid_results_guides)

        def get_retriever(collection_name):
            if collection_name == "hotel_reviews":
                return mock_retriever_reviews
            return mock_retriever_guides

        skill = RAGSearchReviews()

        with patch.object(skill, "_get_retriever", side_effect=get_retriever), \
             patch("src.skills.rag_search_reviews.get_settings", return_value=mock_settings_hybrid_enabled):
            results = await skill.execute(hotel_name="南昌亚朵酒店", city="南昌", top_k=5)

        # 应有结果
        assert len(results) > 0
        assert len(results) <= 5

        # 所有结果都应有 collection 标签
        for r in results:
            assert "collection" in r.get("metadata", {})

        # RRF 分数最高的应排在前面
        scores = [r.get("rrf_score", 0) for r in results]
        assert scores == sorted(scores, reverse=True)

        # 精确匹配 "亚朵" 的文档应排在前面
        top_text = results[0]["text"]
        assert "亚朵" in top_text

    @pytest.mark.asyncio
    async def test_hybrid_pipeline_with_reranker(
        self,
        mock_hybrid_results_reviews,
        mock_hybrid_results_guides,
    ):
        """混合检索 + Reranker：两集合 → 合并 → Reranker 精排"""
        settings = MagicMock()
        settings.rag_hybrid.enabled = True
        settings.rag_hybrid.dense_top_k = 20
        settings.rag_hybrid.sparse_top_k = 20
        settings.rag_hybrid.fusion_top_k = 20
        settings.reranker.enabled = True
        settings.reranker.model = "gte-rerank"
        settings.reranker.fallback_to_rrf = True

        mock_retriever = MagicMock()
        mock_retriever.hybrid_query = AsyncMock(
            side_effect=[mock_hybrid_results_reviews, mock_hybrid_results_guides]
        )

        # Mock Reranker — 让 guide1 排到最高（模拟重排效果）
        async def mock_rerank(query, documents, top_k=5):
            for i, doc in enumerate(documents):
                doc["rerank_score"] = 0.9 - i * 0.1
            documents.sort(key=lambda x: x["rerank_score"], reverse=True)
            return documents[:top_k]

        skill = RAGSearchReviews()

        with patch.object(skill, "_get_retriever", return_value=mock_retriever), \
             patch("src.skills.rag_search_reviews.get_settings", return_value=settings), \
             patch("src.rag.reranker.QwenReranker.rerank", side_effect=mock_rerank):
            results = await skill.execute(hotel_name="南昌亚朵酒店", city="南昌", top_k=3)

        assert len(results) <= 3
        # 所有结果应有 rerank_score
        assert all("rerank_score" in r for r in results)

    @pytest.mark.asyncio
    async def test_reranker_input_defensively_filtered(self):
        """进入 Reranker 前会再次过滤未授权候选。"""
        settings = MagicMock()
        settings.rag_hybrid.enabled = True
        settings.rag_hybrid.dense_top_k = 20
        settings.rag_hybrid.sparse_top_k = 20
        settings.rag_hybrid.fusion_top_k = 20
        settings.reranker.enabled = True
        settings.reranker.model = "gte-rerank"
        settings.reranker.fallback_to_rrf = True

        unauthorized_meta = {
            "status": "active",
            "visible_to_user": False,
            "visible_to_admin": True,
            "city": "南昌",
        }
        mock_retriever = MagicMock()
        mock_retriever.hybrid_query = AsyncMock(
            side_effect=[
                [
                    {
                        "id": "public_doc",
                        "text": "公开评价：酒店干净",
                        "metadata": AUTH_META.copy(),
                        "rrf_score": 0.02,
                    },
                    {
                        "id": "admin_doc",
                        "text": "内部备注：供应商投诉记录",
                        "metadata": unauthorized_meta,
                        "rrf_score": 0.03,
                    },
                ],
                [],
            ]
        )

        async def mock_rerank(query, documents, top_k=5):
            assert [doc["id"] for doc in documents] == ["public_doc"]
            documents[0]["rerank_score"] = 0.9
            return documents

        skill = RAGSearchReviews()
        with patch.object(skill, "_get_retriever", return_value=mock_retriever), \
             patch("src.skills.rag_search_reviews.get_settings", return_value=settings), \
             patch("src.rag.reranker.QwenReranker.rerank", side_effect=mock_rerank):
            results = await skill.execute(hotel_name="南昌亚朵酒店", city="南昌", top_k=5)

        assert [doc["id"] for doc in results] == ["public_doc"]

    @pytest.mark.asyncio
    async def test_hybrid_fallback_to_dense(self, mock_settings_hybrid_disabled):
        """混合检索关闭时降级为原始稠密检索"""
        mock_retriever = MagicMock()
        mock_retriever.query = AsyncMock(return_value=[
            {"text": "南昌亚朵酒店评价", "metadata": AUTH_META.copy(), "distance": 0.15},
        ])

        skill = RAGSearchReviews()

        with patch.object(skill, "_get_retriever", return_value=mock_retriever), \
             patch("src.skills.rag_search_reviews.get_settings", return_value=mock_settings_hybrid_disabled):
            results = await skill.execute(hotel_name="南昌亚朵酒店", city="南昌", top_k=5)

        assert len(results) > 0
        # 应走原始 query() 而非 hybrid_query()
        mock_retriever.query.assert_called()
        mock_retriever.hybrid_query.assert_not_called()

    @pytest.mark.asyncio
    async def test_hybrid_exception_fallback(self, mock_settings_hybrid_enabled):
        """混合检索异常时降级为稠密检索"""
        mock_retriever = MagicMock()
        mock_retriever.hybrid_query = AsyncMock(side_effect=Exception("Hybrid error"))
        mock_retriever.query = AsyncMock(return_value=[
            {
                "text": "降级结果",
                "metadata": {**AUTH_META, "city": "测试"},
                "distance": 0.2,
            },
        ])

        skill = RAGSearchReviews()

        with patch.object(skill, "_get_retriever", return_value=mock_retriever), \
             patch("src.skills.rag_search_reviews.get_settings", return_value=mock_settings_hybrid_enabled):
            results = await skill.execute(hotel_name="测试酒店", city="测试", top_k=5)

        # 应降级成功，不抛异常
        assert len(results) > 0
        assert results[0]["text"] == "降级结果"

    @pytest.mark.asyncio
    async def test_dedup_cross_collection(
        self,
        mock_settings_hybrid_enabled,
    ):
        """跨集合去重：相同 id 保留 rrf_score 更高的"""
        shared_doc = {
            "id": "shared1",
            "text": "南昌亚朵酒店评价",
            "metadata": AUTH_META.copy(),
            "rrf_score": 0.035,
            "dense_rank": 1,
            "sparse_rank": 1,
        }
        reviews_results = [
            shared_doc.copy(),
            {"id": "rev_only", "text": "评价独有", "metadata": AUTH_META.copy(), "rrf_score": 0.020, "dense_rank": 2, "sparse_rank": 3},
        ]
        # 同一 id 在 guides 中有更低的 rrf_score
        shared_doc_lower = shared_doc.copy()
        shared_doc_lower["rrf_score"] = 0.010
        guides_results = [
            shared_doc_lower,
            {"id": "guide_only", "text": "攻略独有", "metadata": AUTH_META.copy(), "rrf_score": 0.025, "dense_rank": 1, "sparse_rank": 2},
        ]

        mock_retriever = MagicMock()
        mock_retriever.hybrid_query = AsyncMock(
            side_effect=[reviews_results, guides_results]
        )

        skill = RAGSearchReviews()

        with patch.object(skill, "_get_retriever", return_value=mock_retriever), \
             patch("src.skills.rag_search_reviews.get_settings", return_value=mock_settings_hybrid_enabled):
            results = await skill.execute(hotel_name="南昌亚朵", city="南昌", top_k=5)

        # shared1 应只出现一次，且保留 rrf_score=0.035
        shared_results = [r for r in results if r["id"] == "shared1"]
        assert len(shared_results) == 1
        assert shared_results[0]["rrf_score"] == 0.035

    @pytest.mark.asyncio
    async def test_output_format_unchanged(
        self,
        mock_settings_hybrid_enabled,
        mock_hybrid_results_reviews,
        mock_hybrid_results_guides,
    ):
        """输出格式与原始 dense 检索兼容（text + metadata 字段存在）"""
        mock_retriever = MagicMock()
        mock_retriever.hybrid_query = AsyncMock(
            side_effect=[mock_hybrid_results_reviews, mock_hybrid_results_guides]
        )

        skill = RAGSearchReviews()

        with patch.object(skill, "_get_retriever", return_value=mock_retriever), \
             patch("src.skills.rag_search_reviews.get_settings", return_value=mock_settings_hybrid_enabled):
            results = await skill.execute(hotel_name="南昌亚朵", city="南昌", top_k=5)

        for r in results:
            assert "text" in r
            assert "metadata" in r
            assert isinstance(r["text"], str)
            assert isinstance(r["metadata"], dict)
