"""搜索引擎工厂 — 根据配置自动选择 Provider"""

from __future__ import annotations

from src.core.settings import get_settings
from src.libs.search.base_search import BaseSearch


def get_search() -> BaseSearch:
    """根据 settings.yaml 中的 search.provider 返回对应实例"""
    provider = get_settings().search.provider.lower()

    if provider == "serpapi":
        from src.libs.search.serpapi_search import SerpAPISearch
        return SerpAPISearch()
    elif provider == "tavily":
        from src.libs.search.tavily_search import TavilySearch
        return TavilySearch()
    else:
        raise ValueError(f"未知的搜索引擎 provider: {provider}（支持: serpapi / tavily）")


__all__ = ["BaseSearch", "get_search"]
