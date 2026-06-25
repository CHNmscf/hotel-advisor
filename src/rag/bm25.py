"""BM25 稀疏检索模块 — 基于关键词的文本检索

Phase G 新增：为 Review Agent 提供稀疏检索能力，
与稠密检索互补，提高酒店名称、品牌名等精确关键词的召回率。

设计要点：
    - 进程内按 collection 懒加载 BM25 索引
    - 中文分词：连续中文字符按 bigram 切分 + 保留完整英文/数字 token
    - Phase 2 可接入 jieba 提升分词质量
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any

from src.rag.permissions import metadata_matches_filter

logger = logging.getLogger(__name__)

# ── 中文分词 ─────────────────────────────────────────────────────────────────

_CHINESE_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_NON_CHINESE_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")


def tokenize_chinese(text: str) -> list[str]:
    """轻量级中文分词：bigram + 英文/数字完整 token

    策略：
        1. 英文和数字保留为完整 token（如 "亚朵S" 中的 "S"）
        2. 连续中文字符用 bigram 切分（如 "南昌亚朵" → ["南昌", "昌亚", "亚朵"]）
        3. 单个中文字符也保留（unigram fallback）

    Phase 2 可替换为 jieba.lcut()
    """
    tokens: list[str] = []
    # 提取英文/数字 token
    for m in _NON_CHINESE_TOKEN_RE.finditer(text):
        tokens.append(m.group().lower())

    # 提取中文 bigram + unigram
    chinese_chars: list[str] = []
    for char in text:
        if _CHINESE_CHAR_RE.match(char):
            chinese_chars.append(char)
        else:
            if chinese_chars:
                tokens.extend(_make_ngrams(chinese_chars))
                chinese_chars = []
    if chinese_chars:
        tokens.extend(_make_ngrams(chinese_chars))

    return tokens


def _make_ngrams(chars: list[str]) -> list[str]:
    """从连续中文字符生成 unigram + bigram"""
    ngrams: list[str] = []
    # unigram
    ngrams.extend(chars)
    # bigram
    for i in range(len(chars) - 1):
        ngrams.append(chars[i] + chars[i + 1])
    return ngrams


# ── BM25 索引 ─────────────────────────────────────────────────────────────────


class BM25Index:
    """轻量级 BM25 索引（进程内，无外部依赖）

    Attributes:
        k1: 词频饱和参数，默认 1.5
        b: 文档长度归一化参数，默认 0.75
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._doc_ids: list[str] = []
        self._doc_texts: list[str] = []
        self._doc_metadatas: list[dict[str, Any]] = []
        self._doc_token_lists: list[list[str]] = []
        self._doc_lengths: list[int] = []
        self._avg_dl: float = 0.0
        self._n_docs: int = 0
        # term -> set of doc indices
        self._inverted_index: dict[str, set[int]] = {}
        # doc_idx -> {term: freq}
        self._term_freqs: list[dict[str, int]] = []
        self._is_built = False

    @property
    def is_empty(self) -> bool:
        return self._n_docs == 0

    def add_documents(
        self,
        texts: list[str],
        ids: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        """添加文档到索引（自动重建）"""
        metadatas = metadatas or [{} for _ in texts]

        for i, (text, doc_id) in enumerate(zip(texts, ids)):
            tokens = tokenize_chinese(text)
            doc_idx = self._n_docs
            metadata = metadatas[i] if i < len(metadatas) else {}

            self._doc_ids.append(doc_id)
            self._doc_texts.append(text)
            self._doc_metadatas.append(metadata or {})
            self._doc_token_lists.append(tokens)
            self._doc_lengths.append(len(tokens))

            # 词频统计
            tf: dict[str, int] = {}
            for token in tokens:
                tf[token] = tf.get(token, 0) + 1
            self._term_freqs.append(tf)

            # 倒排索引
            for token in set(tokens):
                if token not in self._inverted_index:
                    self._inverted_index[token] = set()
                self._inverted_index[token].add(doc_idx)

            self._n_docs += 1

        # 更新平均文档长度
        if self._n_docs > 0:
            self._avg_dl = sum(self._doc_lengths) / self._n_docs
        self._is_built = True

    def query(
        self,
        query_text: str,
        top_k: int = 20,
        where: dict[str, Any] | None = None,
    ) -> list[dict]:
        """BM25 检索

        Args:
            query_text: 查询文本
            top_k: 返回结果数量
            where: metadata 过滤条件

        Returns:
            [{"id": str, "text": str, "metadata": dict, "sparse_score": float, "sparse_rank": int}, ...]
        """
        if not self._is_built or self._n_docs == 0:
            return []

        query_tokens = tokenize_chinese(query_text)
        if not query_tokens:
            return []

        # 计算每个文档的 BM25 得分
        scores: list[float] = [0.0] * self._n_docs

        for term in query_tokens:
            if term not in self._inverted_index:
                continue

            doc_indices = self._inverted_index[term]
            # IDF: log((N - df + 0.5) / (df + 0.5) + 1)
            df = len(doc_indices)
            idf = math.log((self._n_docs - df + 0.5) / (df + 0.5) + 1.0)

            for doc_idx in doc_indices:
                if not metadata_matches_filter(self._doc_metadatas[doc_idx], where):
                    continue
                tf = self._term_freqs[doc_idx].get(term, 0)
                dl = self._doc_lengths[doc_idx]
                # BM25 TF 归一化
                tf_norm = (tf * (self.k1 + 1)) / (
                    tf + self.k1 * (1 - self.b + self.b * dl / self._avg_dl)
                )
                scores[doc_idx] += idf * tf_norm

        # 排序取 Top K
        scored_indices = [
            (idx, score) for idx, score in enumerate(scores) if score > 0
        ]
        scored_indices.sort(key=lambda x: x[1], reverse=True)
        top_results = scored_indices[:top_k]

        results: list[dict] = []
        for rank, (doc_idx, score) in enumerate(top_results, start=1):
            results.append({
                "id": self._doc_ids[doc_idx],
                "text": self._doc_texts[doc_idx],
                "metadata": self._doc_metadatas[doc_idx],
                "sparse_score": score,
                "sparse_rank": rank,
            })

        return results


# ── 全局索引缓存 ──────────────────────────────────────────────────────────────

_INDEX_CACHE: dict[str, BM25Index] = {}


def get_bm25_index(collection_name: str) -> BM25Index:
    """获取指定 collection 的 BM25 索引（懒加载，进程内缓存）"""
    if collection_name not in _INDEX_CACHE:
        _INDEX_CACHE[collection_name] = BM25Index()
    return _INDEX_CACHE[collection_name]


def build_bm25_index_from_chroma(collection_name: str) -> BM25Index:
    """从 ChromaDB collection 构建 BM25 索引

    首次查询时调用，后续复用缓存。
    """
    if collection_name in _INDEX_CACHE and not _INDEX_CACHE[collection_name].is_empty:
        return _INDEX_CACHE[collection_name]

    import chromadb
    from chromadb.config import Settings as ChromaSettings
    from src.core.settings import PROJECT_ROOT, get_settings

    cfg = get_settings().rag
    persist_path = str(PROJECT_ROOT / cfg.persist_path)

    try:
        client = chromadb.PersistentClient(
            path=persist_path,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        collection = client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

        # 获取所有文档
        all_docs = collection.get(include=["documents", "metadatas"])
        if not all_docs or not all_docs.get("documents"):
            logger.info("Collection '%s' is empty, BM25 index will be empty", collection_name)
            _INDEX_CACHE[collection_name] = BM25Index()
            return _INDEX_CACHE[collection_name]

        ids = all_docs["ids"]
        documents = all_docs["documents"]
        metadatas = all_docs.get("metadatas")

        index = BM25Index()
        index.add_documents(texts=documents, ids=ids, metadatas=metadatas)
        _INDEX_CACHE[collection_name] = index

        logger.info(
            "Built BM25 index for collection '%s': %d documents",
            collection_name,
            len(documents),
        )
    except Exception as e:
        logger.warning("Failed to build BM25 index for '%s': %s", collection_name, e)
        _INDEX_CACHE[collection_name] = BM25Index()

    return _INDEX_CACHE[collection_name]


def clear_bm25_cache(collection_name: str | None = None) -> None:
    """清除 BM25 索引缓存（测试/重建时使用）"""
    if collection_name is None:
        _INDEX_CACHE.clear()
    else:
        _INDEX_CACHE.pop(collection_name, None)
