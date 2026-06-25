"""BM25 稀疏检索模块单元测试 (Phase G)"""

import pytest

from src.rag.bm25 import (
    BM25Index,
    tokenize_chinese,
    _make_ngrams,
    clear_bm25_cache,
)
from src.rag.permissions import build_rag_filter


# ── 分词测试 ──────────────────────────────────────────────────────────────────


class TestTokenizeChinese:
    """轻量级中文分词测试"""

    def test_pure_chinese(self):
        tokens = tokenize_chinese("南昌亚朵酒店")
        # 应包含 unigram + bigram
        assert "南" in tokens
        assert "昌" in tokens
        assert "南昌" in tokens
        assert "亚朵" in tokens
        assert "酒店" in tokens

    def test_english_preserved(self):
        tokens = tokenize_chinese("亚朵S酒店")
        assert "s" in tokens  # 英文小写化
        assert "亚朵" in tokens
        assert "酒店" in tokens

    def test_numbers_preserved(self):
        tokens = tokenize_chinese("汉庭3.0酒店")
        assert "3" in tokens
        assert "0" in tokens
        assert "汉庭" in tokens

    def test_mixed_content(self):
        tokens = tokenize_chinese("南昌亚朵S酒店 住宿体验评价 WiFi很好")
        assert "南昌" in tokens
        assert "亚朵" in tokens
        assert "s" in tokens
        assert "wifi" in tokens
        assert "住宿" in tokens
        assert "体验" in tokens

    def test_empty_string(self):
        tokens = tokenize_chinese("")
        assert tokens == []

    def test_pure_english(self):
        tokens = tokenize_chinese("Hilton Hotel")
        assert "hilton" in tokens
        assert "hotel" in tokens


class TestMakeNgrams:
    """ngram 生成测试"""

    def test_single_char(self):
        result = _make_ngrams(["好"])
        assert result == ["好"]

    def test_two_chars(self):
        result = _make_ngrams(["南", "昌"])
        assert "南" in result
        assert "昌" in result
        assert "南昌" in result

    def test_three_chars(self):
        result = _make_ngrams(["亚", "朵", "酒"])
        assert "亚朵" in result
        assert "朵酒" in result
        assert "亚" in result


# ── BM25 索引测试 ─────────────────────────────────────────────────────────────


class TestBM25Index:
    """BM25 索引核心功能测试"""

    @pytest.fixture
    def sample_index(self):
        """构建示例索引"""
        index = BM25Index()
        texts = [
            "南昌亚朵酒店非常干净，位置很好，靠近地铁站",
            "上海浦东全季酒店性价比很高，早餐丰富",
            "杭州西湖附近的亚朵轻居，装修现代简约风格",
            "南昌红谷滩万达嘉华酒店，五星级商务酒店",
            "深圳南山区桔子水晶酒店，交通便利",
        ]
        ids = ["doc1", "doc2", "doc3", "doc4", "doc5"]
        index.add_documents(texts=texts, ids=ids)
        return index

    def test_empty_index(self):
        index = BM25Index()
        assert index.is_empty
        results = index.query("南昌酒店")
        assert results == []

    def test_add_documents(self, sample_index):
        assert not sample_index.is_empty
        assert sample_index._n_docs == 5

    def test_query_hotel_name(self, sample_index):
        """酒店名应精确命中"""
        results = sample_index.query("亚朵酒店", top_k=3)
        assert len(results) > 0
        # 包含"亚朵"的文档应排前面
        top_texts = [r["text"] for r in results[:2]]
        assert any("亚朵" in t for t in top_texts)

    def test_query_city_name(self, sample_index):
        """城市名应命中对应文档"""
        results = sample_index.query("南昌", top_k=3)
        assert len(results) > 0
        top_texts = [r["text"] for r in results[:2]]
        assert any("南昌" in t for t in top_texts)

    def test_query_returns_scores(self, sample_index):
        """结果应包含分数和排名"""
        results = sample_index.query("南昌亚朵", top_k=3)
        assert len(results) > 0
        first = results[0]
        assert "sparse_score" in first
        assert "sparse_rank" in first
        assert first["sparse_score"] > 0
        assert first["sparse_rank"] == 1

    def test_query_top_k_limit(self, sample_index):
        """top_k 限制生效"""
        results = sample_index.query("酒店", top_k=2)
        assert len(results) <= 2

    def test_query_no_match(self, sample_index):
        """完全无关查询返回空或低分"""
        results = sample_index.query("ZZZZXXX", top_k=3)
        # 没有任何匹配
        assert len(results) == 0

    def test_score_ordering(self, sample_index):
        """结果应按分数降序排列"""
        results = sample_index.query("南昌酒店干净", top_k=5)
        if len(results) > 1:
            scores = [r["sparse_score"] for r in results]
            assert scores == sorted(scores, reverse=True)

    def test_combined_query(self, sample_index):
        """组合查询：酒店名 + 城市"""
        results = sample_index.query("南昌亚朵酒店 住宿体验评价", top_k=3)
        assert len(results) > 0
        # 同时包含南昌和亚朵的文档应得分最高
        assert "南昌" in results[0]["text"] and "亚朵" in results[0]["text"]

    def test_query_applies_metadata_permission_filter(self):
        """BM25 路径必须应用 RAG metadata 权限过滤。"""
        index = BM25Index()
        index.add_documents(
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

        user_results = index.query("内部 供应商", where=build_rag_filter(role="user"))
        assert user_results == []

        admin_results = index.query("内部 供应商", where=build_rag_filter(role="admin"))
        assert len(admin_results) == 1
        assert admin_results[0]["id"] == "admin_doc"
        assert admin_results[0]["metadata"]["visible_to_admin"] is True


# ── 缓存测试 ──────────────────────────────────────────────────────────────────


class TestBM25Cache:
    """BM25 索引缓存测试"""

    def setup_method(self):
        clear_bm25_cache()

    def teardown_method(self):
        clear_bm25_cache()

    def test_clear_cache_all(self):
        from src.rag.bm25 import _INDEX_CACHE, get_bm25_index
        get_bm25_index("test_collection")
        assert "test_collection" in _INDEX_CACHE
        clear_bm25_cache()
        assert "test_collection" not in _INDEX_CACHE

    def test_clear_cache_specific(self):
        from src.rag.bm25 import _INDEX_CACHE, get_bm25_index
        get_bm25_index("col_a")
        get_bm25_index("col_b")
        clear_bm25_cache("col_a")
        assert "col_a" not in _INDEX_CACHE
        assert "col_b" in _INDEX_CACHE
