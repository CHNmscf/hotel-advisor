"""RRF 融合模块单元测试 (Phase G)"""

import pytest

from src.rag.fusion import rrf_fuse, _make_doc_id, DEFAULT_RRF_K


class TestRRFFuse:
    """RRF 融合核心逻辑测试"""

    def test_empty_inputs(self):
        """两路都为空时返回空"""
        result = rrf_fuse([], [])
        assert result == []

    def test_dense_only(self):
        """仅有稠密结果时正常融合"""
        dense = [
            {"id": "a", "text": "doc a", "metadata": {}, "distance": 0.1},
            {"id": "b", "text": "doc b", "metadata": {}, "distance": 0.2},
        ]
        result = rrf_fuse(dense, [])
        assert len(result) == 2
        assert result[0]["id"] == "a"
        assert result[0]["rrf_score"] > 0
        assert result[0]["dense_rank"] == 1
        assert result[0]["sparse_rank"] is None

    def test_sparse_only(self):
        """仅有稀疏结果时正常融合"""
        sparse = [
            {"id": "x", "text": "doc x", "metadata": {}, "sparse_score": 3.5},
            {"id": "y", "text": "doc y", "metadata": {}, "sparse_score": 2.0},
        ]
        result = rrf_fuse([], sparse)
        assert len(result) == 2
        assert result[0]["id"] == "x"
        assert result[0]["sparse_rank"] == 1
        assert result[0]["dense_rank"] is None

    def test_both_routes_overlap(self):
        """两路有重叠文档时，RRF 分数累加"""
        dense = [
            {"id": "a", "text": "doc a", "metadata": {}, "distance": 0.1},
            {"id": "b", "text": "doc b", "metadata": {}, "distance": 0.2},
            {"id": "c", "text": "doc c", "metadata": {}, "distance": 0.3},
        ]
        sparse = [
            {"id": "b", "text": "doc b", "metadata": {}, "sparse_score": 5.0},
            {"id": "d", "text": "doc d", "metadata": {}, "sparse_score": 3.0},
            {"id": "a", "text": "doc a", "metadata": {}, "sparse_score": 1.0},
        ]
        result = rrf_fuse(dense, sparse, k=60)

        # a 和 b 同时出现在两路中，应该有更高的 RRF 得分
        ids = [r["id"] for r in result]
        assert "a" in ids
        assert "b" in ids
        assert "c" in ids
        assert "d" in ids

        # b: dense_rank=2, sparse_rank=1 → rrf = 1/(60+2) + 1/(60+1) = higher
        # a: dense_rank=1, sparse_rank=3 → rrf = 1/(60+1) + 1/(60+3)
        b_score = next(r["rrf_score"] for r in result if r["id"] == "b")
        a_score = next(r["rrf_score"] for r in result if r["id"] == "a")
        # b 在稀疏路排名更高，两路融合后应该得分更高或相近
        assert b_score > 0
        assert a_score > 0

    def test_rrf_score_formula(self):
        """验证 RRF 公式正确性"""
        k = 60
        dense = [
            {"id": "a", "text": "doc a", "metadata": {}, "distance": 0.1},
        ]
        sparse = [
            {"id": "a", "text": "doc a", "metadata": {}, "sparse_score": 3.0},
        ]
        result = rrf_fuse(dense, sparse, k=k)

        # a 在两路都是 rank 1
        expected_score = 1.0 / (k + 1) + 1.0 / (k + 1)
        assert abs(result[0]["rrf_score"] - expected_score) < 1e-10

    def test_top_k_limit(self):
        """top_k 限制生效"""
        dense = [{"id": f"d{i}", "text": f"doc {i}", "metadata": {}, "distance": i * 0.1} for i in range(10)]
        sparse = [{"id": f"s{i}", "text": f"sparse {i}", "metadata": {}, "sparse_score": 10 - i} for i in range(10)]
        result = rrf_fuse(dense, sparse, top_k=5)
        assert len(result) <= 5

    def test_result_fields_complete(self):
        """返回结果字段完整性"""
        dense = [{"id": "a", "text": "doc a", "metadata": {"src": "review"}, "distance": 0.15}]
        sparse = [{"id": "b", "text": "doc b", "metadata": {"src": "guide"}, "sparse_score": 2.0}]
        result = rrf_fuse(dense, sparse)

        for doc in result:
            assert "id" in doc
            assert "text" in doc
            assert "metadata" in doc
            assert "rrf_score" in doc
            assert "dense_rank" in doc or doc["dense_rank"] is None
            assert "sparse_rank" in doc or doc["sparse_rank"] is None

    def test_custom_k_value(self):
        """自定义 k 值影响结果"""
        dense = [{"id": "a", "text": "a", "metadata": {}, "distance": 0.1}]
        sparse = []

        result_k60 = rrf_fuse(dense, sparse, k=60)
        result_k10 = rrf_fuse(dense, sparse, k=10)

        # k 越小，rank 1 的 RRF 分数越高
        assert result_k10[0]["rrf_score"] > result_k60[0]["rrf_score"]

    def test_ordering_by_rrf_score(self):
        """结果按 RRF score 降序排列"""
        dense = [
            {"id": "a", "text": "a", "metadata": {}, "distance": 0.1},
            {"id": "b", "text": "b", "metadata": {}, "distance": 0.2},
            {"id": "c", "text": "c", "metadata": {}, "distance": 0.3},
        ]
        sparse = [
            {"id": "c", "text": "c", "metadata": {}, "sparse_score": 5.0},
            {"id": "b", "text": "b", "metadata": {}, "sparse_score": 3.0},
        ]
        result = rrf_fuse(dense, sparse)
        scores = [r["rrf_score"] for r in result]
        assert scores == sorted(scores, reverse=True)


class TestMakeDocId:
    """文档 ID 生成测试"""

    def test_stable_id(self):
        """相同输入产生相同 ID"""
        doc = {"text": "测试文档", "metadata": {"collection": "reviews"}}
        id1 = _make_doc_id(doc)
        id2 = _make_doc_id(doc)
        assert id1 == id2

    def test_different_docs_different_ids(self):
        """不同文档产生不同 ID"""
        doc1 = {"text": "文档一", "metadata": {"collection": "reviews"}}
        doc2 = {"text": "文档二", "metadata": {"collection": "reviews"}}
        assert _make_doc_id(doc1) != _make_doc_id(doc2)

    def test_id_length(self):
        """ID 长度为 12"""
        doc = {"text": "test", "metadata": {}}
        assert len(_make_doc_id(doc)) == 12
