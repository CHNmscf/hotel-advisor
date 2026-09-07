"""Skill 抽象基类 — 可插拔技能模块

每个 Skill 代表 Agent 的一项独立能力（如"搜索酒店"、"分析图片"），
通过装饰器注册到对应 Agent，支持运行时动态加载。
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

logger = logging.getLogger(__name__)

# Skill 全局注册表
_SKILL_REGISTRY: dict[str, type["BaseSkill"]] = {}


def register_skill(name: str):
    """Skill 注册装饰器

    Usage:
        @register_skill("search_hotels_online")
        class SearchHotelsOnline(BaseSkill):
            ...
    """

    def decorator(cls: type[BaseSkill]) -> type[BaseSkill]:
        _SKILL_REGISTRY[name] = cls
        logger.info("Skill registered: %s -> %s", name, cls.__name__)
        return cls

    return decorator


def get_skill(name: str) -> "BaseSkill":
    """按名称获取 Skill 实例"""
    if name not in _SKILL_REGISTRY:
        raise KeyError(f"Skill '{name}' not found. Available: {list(_SKILL_REGISTRY.keys())}")
    return _SKILL_REGISTRY[name]()


def list_skills() -> list[str]:
    """列出所有已注册 Skill 名称"""
    return list(_SKILL_REGISTRY.keys())


class BaseSkill(ABC):
    """Skill 抽象基类"""

    @property
    @abstractmethod
    def name(self) -> str:
        """Skill 唯一名称"""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Skill 功能描述（用于 Agent 的工具选择）"""
        ...

    @abstractmethod
    async def execute(self, **kwargs: Any) -> Any:
        """执行 Skill

        Args:
            **kwargs: Skill 特有的输入参数

        Returns:
            Skill 执行结果
        """
        ...
