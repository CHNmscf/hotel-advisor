"""Reranker 精排模块单元测试 (Phase G)"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from src.rag.reranker import QwenReranker


class TestQwenReranker:
    """Reranker 核心功能测试"""

    @pytest.fixture
    def reranker(self):
        return QwenReranker(model="gte-rerank", fallback_to_rrf=True)

    @pytest.fixture
    def sample_documents(self):
        return [
            {"id": "a", "text": "南昌亚朵酒店非常干净", "rrf_score": 0.033, "metadata": {}},
            {"id": "b", "text": "上海全季酒店性价比高", "rrf_score": 0.030, "metadata": {}},
            {"id": "c", "text": "杭州西湖附近的民宿", "rrf_score": 0.028, "metadata": {}},
            {"id": "d", "text": "深圳南山桔子水晶酒店", "rrf_score": 0.025, "metadata": {}},
            {"id": "e", "text": "北京三里屯附近酒店", "rrf_score": 0.022, "metadata": {}},
            {"id": "f", "text": "广州塔旁边的酒店很贵", "rrf_score": 0.020, "metadata": {}},
        ]

    @pytest.mark.asyncio
    async def test_empty_documents(self, reranker):
        """空文档列表返回空"""
        result = await reranker.rerank("test query", [])
        assert result == []

    @pytest.mark.asyncio
    async def test_documents_less_than_top_k(self, reranker):
        """候选不足 top_k 时直接返回全部"""
        docs = [
            {"id": "a", "text": "doc a", "rrf_score": 0.5, "metadata": {}},
            {"id": "b", "text": "doc b", "rrf_score": 0.3, "metadata": {}},
        ]
        result = await reranker.rerank("query", docs, top_k=5)
        assert len(result) == 2
        assert all("rerank_score" in d for d in result)

    @pytest.mark.asyncio
    async def test_fallback_on_api_failure(self, reranker, sample_documents):
        """API 调用失败时降级为 RRF 顺序"""
        with patch.object(
            reranker, "_call_dashscope_rerank", side_effect=Exception("API error")
        ):
            result = await reranker.rerank("南昌亚朵", sample_documents, top_k=3)

        # 应降级为 RRF 前 3
        assert len(result) == 3
        assert result[0]["id"] == "a"  # rrf_score 最高的
        assert result[0]["rerank_score"] == result[0]["rrf_score"]

    @pytest.mark.asyncio
    async def test_fallback_disabled_raises(self, sample_documents):
        """fallback_to_rrf=False 时，API 失败应抛异常"""
        reranker = QwenReranker(model="gte-rerank", fallback_to_rrf=False)
        with patch.object(
            reranker, "_call_dashscope_rerank", side_effect=Exception("API error")
        ):
            with pytest.raises(Exception, match="API error"):
                await reranker.rerank("query", sample_documents, top_k=3)

    @pytest.mark.asyncio
    async def test_successful_rerank(self, reranker, sample_documents):
        """成功调用 rerank API 时返回重排序结果"""
        mock_response = [
            {"id": "c", "text": "杭州西湖附近的民宿", "rrf_score": 0.028, "metadata": {}, "rerank_score": 0.95},
            {"id": "a", "text": "南昌亚朵酒店非常干净", "rrf_score": 0.033, "metadata": {}, "rerank_score": 0.88},
            {"id": "b", "text": "上海全季酒店性价比高", "rrf_score": 0.030, "metadata": {}, "rerank_score": 0.75},
        ]
        with patch.object(
            reranker, "_call_dashscope_rerank", new_callable=AsyncMock, return_value=mock_response
        ):
            result = await reranker.rerank("杭州西湖附近酒店", sample_documents, top_k=3)

        assert len(result) == 3
        # 重排序后 c 应在第一位
        assert result[0]["id"] == "c"
        assert result[0]["rerank_score"] == 0.95

    @pytest.mark.asyncio
    async def test_no_api_key_triggers_fallback(self, reranker, sample_documents):
        """DASHSCOPE_API_KEY 未设置时触发降级"""
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": ""}, clear=False):
            result = await reranker.rerank("query", sample_documents, top_k=3)

        # 应降级（因为 _call_dashscope_rerank 会抛 ValueError）
        assert len(result) == 3
        assert result[0]["rerank_score"] == result[0]["rrf_score"]


class TestRerankerFallback:
    """降级策略测试"""

    def test_fallback_preserves_order(self):
        """降级时保持 RRF 原始顺序"""
        docs = [
            {"id": "a", "text": "a", "rrf_score": 0.05},
            {"id": "b", "text": "b", "rrf_score": 0.04},
            {"id": "c", "text": "c", "rrf_score": 0.03},
            {"id": "d", "text": "d", "rrf_score": 0.02},
        ]
        result = QwenReranker._fallback(docs, top_k=2)
        assert len(result) == 2
        assert result[0]["id"] == "a"
        assert result[1]["id"] == "b"
        assert result[0]["rerank_score"] == 0.05

    def test_fallback_with_empty_docs(self):
        """空文档降级返回空"""
        result = QwenReranker._fallback([], top_k=5)
        assert result == []
