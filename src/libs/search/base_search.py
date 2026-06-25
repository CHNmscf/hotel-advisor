"""搜索引擎抽象基类 — 可插拔设计

所有搜索引擎实现（SerpAPI、Google Custom Search、Bing 等）
均需实现此接口，通过配置切换。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class SearchResult(BaseModel):
    """单条搜索结果的标准格式"""

    title: str = Field(description="搜索结果标题")
    link: str = Field(description="结果链接")
    snippet: str = Field(default="", description="摘要文本")
    source: str = Field(default="", description="来源平台标识")
    thumbnail: str | None = Field(default=None, description="缩略图 URL")
    extra: dict[str, Any] = Field(default_factory=dict, description="平台特有的额外字段")


class ImageSearchResult(BaseModel):
    """图片搜索结果"""

    title: str = ""
    image_url: str = Field(description="原图 URL")
    thumbnail_url: str = Field(default="", description="缩略图 URL")
    source_url: str = Field(default="", description="来源页面 URL")
    width: int | None = None
    height: int | None = None


class BaseSearch(ABC):
    """搜索引擎抽象基类"""

    @abstractmethod
    async def search(
        self,
        query: str,
        *,
        num_results: int = 10,
        location: str | None = None,
    ) -> list[SearchResult]:
        """执行文本搜索

        Args:
            query: 搜索关键词
            num_results: 返回结果数量
            location: 搜索地域限定

        Returns:
            标准化的搜索结果列表
        """
        ...

    @abstractmethod
    async def search_images(
        self,
        query: str,
        *,
        num_results: int = 10,
    ) -> list[ImageSearchResult]:
        """执行图片搜索

        Args:
            query: 搜索关键词
            num_results: 返回图片数量

        Returns:
            图片搜索结果列表
        """
        ...
