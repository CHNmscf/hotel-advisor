"""ChromaRetriever.hybrid_query 单元测试 (Phase G)"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from src.rag.bm25 import BM25Index
from src.rag.permissions import build_rag_filter
from src.rag.retriever import ChromaRetriever


class TestHybridQuery:
    """hybrid_query 核心逻辑测试"""

    @pytest.fixture
    def retriever(self):
        """创建一个 mock embedder 的 retriever"""
        mock_embedder = MagicMock()
        mock_embedder.embed_text = AsyncMock(return_value=[0.1] * 768)
        return ChromaRetriever(collection_name="hotel_reviews", embedder=mock_embedder)

    @pytest.fixture
    def mock_chroma_results(self):
        """模拟 ChromaDB 查询结果"""
        return {
            "ids": [["id1", "id2", "id3"]],
            "documents": [["南昌亚朵酒店很干净", "上海全季酒店不错", "杭州民宿推荐"]],
            "metadatas": [[{"src": "ctrip"}, {"src": "meituan"}, {"src": "guide"}]],
            "distances": [[0.1, 0.2, 0.3]],
        }

    @pytest.fixture
    def mock_bm25_results(self):
        """模拟 BM25 查询结果"""
        return [
            {"id": "id1", "text": "南昌亚朵酒店很干净", "sparse_score": 5.0, "sparse_rank": 1},
            {"id": "id4", "text": "南昌红谷滩住宿推荐", "sparse_score": 3.0, "sparse_rank": 2},
            {"id": "id2", "text": "上海全季酒店不错", "sparse_score": 1.5, "sparse_rank": 3},
        ]

    @pytest.mark.asyncio
    async def test_both_routes_success(self, retriever, mock_chroma_results, mock_bm25_results):
        """两路都成功时返回 RRF 融合结果"""
        mock_collection = MagicMock()
        mock_collection.query.return_value = mock_chroma_results

        mock_bm25 = MagicMock()
        mock_bm25.is_empty = False
        mock_bm25.query.return_value = mock_bm25_results

        with patch.object(retriever, "_get_collection", return_value=mock_collection), \
             patch("src.rag.retriever.build_bm25_index_from_chroma", return_value=mock_bm25):
            results = await retriever.hybrid_query("南昌亚朵酒店 住宿体验评价")

        assert len(results) > 0
        # id1 在两路都出现，应有更高的 RRF 分数
        ids = [r["id"] for r in results]
        assert "id1" in ids
        # 每条结果都有 rrf_score
        assert all("rrf_score" in r for r in results)

    @pytest.mark.asyncio
    async def test_dense_only_fallback(self, retriever, mock_chroma_results):
        """BM25 失败时降级为纯稠密检索"""
        mock_collection = MagicMock()
        mock_collection.query.return_value = mock_chroma_results

        mock_bm25 = MagicMock()
        mock_bm25.is_empty = True

        with patch.object(retriever, "_get_collection", return_value=mock_collection), \
             patch("src.rag.retriever.build_bm25_index_from_chroma", return_value=mock_bm25):
            results = await retriever.hybrid_query("南昌酒店")

        assert len(results) == 3
        # 应有 rrf_score 字段（降级公式）
        assert all("rrf_score" in r for r in results)
        # sparse_rank 应为 None（BM25 未参与）
        assert all(r.get("sparse_rank") is None for r in results)

    @pytest.mark.asyncio
    async def test_sparse_only_fallback(self, retriever, mock_bm25_results):
        """Embedding 失败时降级为纯 BM25"""
        retriever._embedder.embed_text = AsyncMock(return_value=[])

        mock_bm25 = MagicMock()
        mock_bm25.is_empty = False
        mock_bm25.query.return_value = mock_bm25_results

        with patch("src.rag.retriever.build_bm25_index_from_chroma", return_value=mock_bm25):
            results = await retriever.hybrid_query("南昌亚朵")

        assert len(results) > 0
        assert all("rrf_score" in r for r in results)
        # dense_rank 应为 None（Embedding 未参与）
        assert all(r.get("dense_rank") is None for r in results)

    @pytest.mark.asyncio
    async def test_sparse_only_fallback_applies_metadata_filter(self, retriever):
        """即使 dense 失败，BM25 降级路径也不能绕过权限 metadata。"""
        retriever._embedder.embed_text = AsyncMock(return_value=[])

        bm25 = BM25Index()
        bm25.add_documents(
            texts=["公开评价：酒店干净", "内部备注：供应商投诉记录"],
            ids=["public_doc", "admin_doc"],
            metadatas=[
                {
                    "status": "active",
                    "visible_to_user": True,
                    "visible_to_admin": True,
                },
                {
                    "status": "active",
                    "visible_to_user": False,
                    "visible_to_admin": True,
                },
            ],
        )

        with patch("src.rag.retriever.build_bm25_index_from_chroma", return_value=bm25):
            user_results = await retriever.hybrid_query(
                "内部 供应商",
                where=build_rag_filter(role="user"),
            )
            admin_results = await retriever.hybrid_query(
                "内部 供应商",
                where=build_rag_filter(role="admin"),
            )

        assert user_results == []
        assert len(admin_results) == 1
        assert admin_results[0]["id"] == "admin_doc"

    @pytest.mark.asyncio
    async def test_both_routes_fail(self, retriever):
        """两路都失败时返回空列表"""
        retriever._embedder.embed_text = AsyncMock(side_effect=Exception("Embedding error"))

        with patch("src.rag.retriever.build_bm25_index_from_chroma", side_effect=Exception("BM25 error")):
            results = await retriever.hybrid_query("任意查询")

        assert results == []

    @pytest.mark.asyncio
    async def test_fusion_top_k_limit(self, retriever, mock_chroma_results, mock_bm25_results):
        """fusion_top_k 参数限制结果数量"""
        mock_collection = MagicMock()
        mock_collection.query.return_value = mock_chroma_results

        mock_bm25 = MagicMock()
        mock_bm25.is_empty = False
        mock_bm25.query.return_value = mock_bm25_results

        with patch.object(retriever, "_get_collection", return_value=mock_collection), \
             patch("src.rag.retriever.build_bm25_index_from_chroma", return_value=mock_bm25):
            results = await retriever.hybrid_query("南昌", fusion_top_k=2)

        assert len(results) <= 2

    @pytest.mark.asyncio
    async def test_result_fields_complete(self, retriever, mock_chroma_results, mock_bm25_results):
        """融合后结果字段完整性"""
        mock_collection = MagicMock()
        mock_collection.query.return_value = mock_chroma_results

        mock_bm25 = MagicMock()
        mock_bm25.is_empty = False
        mock_bm25.query.return_value = mock_bm25_results

        with patch.object(retriever, "_get_collection", return_value=mock_collection), \
             patch("src.rag.retriever.build_bm25_index_from_chroma", return_value=mock_bm25):
            results = await retriever.hybrid_query("南昌亚朵")

        for doc in results:
            assert "id" in doc
            assert "text" in doc
            assert "rrf_score" in doc
            # dense_rank 和 sparse_rank 至少一个不为 None
            has_rank = doc.get("dense_rank") is not None or doc.get("sparse_rank") is not None
            assert has_rank

    @pytest.mark.asyncio
    async def test_original_query_unchanged(self, retriever):
        """原始 query() 方法不受影响"""
        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["x1"]],
            "documents": [["test doc"]],
            "metadatas": [[{"k": "v"}]],
            "distances": [[0.15]],
        }
        with patch.object(retriever, "_get_collection", return_value=mock_collection):
            results = await retriever.query("test", top_k=5)

        assert len(results) == 1
        assert results[0]["text"] == "test doc"
        assert results[0]["distance"] == 0.15
        # 原始 query 不应有 rrf_score 字段
        assert "rrf_score" not in results[0]
