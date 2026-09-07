"""Qwen Embedding 封装 — DashScope text-embedding-v3"""

from __future__ import annotations

import logging

from src.libs.llm.base_llm import BaseLLM

logger = logging.getLogger(__name__)


class QwenEmbedder:
    """文本向量化封装"""

    def __init__(self, llm: BaseLLM | None = None) -> None:
        self._llm = llm

    def _get_llm(self) -> BaseLLM:
        if self._llm is None:
            from src.libs.llm.qwen_llm import QwenLLM
            self._llm = QwenLLM()
        return self._llm

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """批量文本向量化"""
        if not texts:
            return []
        llm = self._get_llm()
        return await llm.embed(texts)

    async def embed_text(self, text: str) -> list[float]:
        """单条文本向量化"""
        results = await self.embed_texts([text])
        return results[0] if results else []
