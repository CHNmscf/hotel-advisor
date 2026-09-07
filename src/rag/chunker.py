"""文本切分器 — RecursiveCharacterTextSplitter 封装"""

from __future__ import annotations

from src.core.settings import get_settings


def get_text_splitter():
    """获取文本切分器实例"""
    from langchain.text_splitter import RecursiveCharacterTextSplitter

    cfg = get_settings().rag
    return RecursiveCharacterTextSplitter(
        chunk_size=cfg.chunk_size,
        chunk_overlap=cfg.chunk_overlap,
        separators=["\n\n", "\n", "。", "！", "？", ".", " ", ""],
    )


def split_text(text: str, metadata: dict | None = None) -> list[dict]:
    """将文本切分为 chunks

    Returns:
        [{"text": "...", "metadata": {...}}, ...]
    """
    splitter = get_text_splitter()
    chunks = splitter.split_text(text)
    base_meta = metadata or {}
    return [
        {"text": chunk, "metadata": {**base_meta, "chunk_index": i}}
        for i, chunk in enumerate(chunks)
    ]
