"""LLM 抽象基类 — 可插拔设计

所有 LLM 实现（Qwen、OpenAI、DeepSeek 等）均需实现此接口，
通过 settings.yaml 中的 provider 字段决定运行时使用哪个实现。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseLLM(ABC):
    """文本 LLM 抽象基类"""

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """发送聊天消息，返回助手回复文本

        Args:
            messages: OpenAI 格式的消息列表 [{"role": "user", "content": "..."}]
            model: 覆盖默认模型
            temperature: 覆盖默认温度
            max_tokens: 覆盖默认最大 token 数

        Returns:
            助手回复的纯文本
        """
        ...

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """将文本列表转换为向量列表

        Args:
            texts: 待向量化的文本列表

        Returns:
            对应的向量列表，每个向量为 float 列表
        """
        ...


class BaseVisionLLM(ABC):
    """视觉 LLM 抽象基类"""

    @abstractmethod
    async def analyze_image(
        self,
        image_url: str,
        prompt: str,
        *,
        model: str | None = None,
    ) -> str:
        """分析图片并返回文本描述

        Args:
            image_url: 图片 URL 或 base64 data URI
            prompt: 分析指令
            model: 覆盖默认视觉模型

        Returns:
            Vision LLM 生成的文本描述
        """
        ...

    @abstractmethod
    async def analyze_images(
        self,
        image_urls: list[str],
        prompt: str,
        *,
        model: str | None = None,
    ) -> str:
        """批量分析多张图片

        Args:
            image_urls: 图片 URL 列表
            prompt: 分析指令
            model: 覆盖默认视觉模型

        Returns:
            Vision LLM 生成的综合文本描述
        """
        ...
