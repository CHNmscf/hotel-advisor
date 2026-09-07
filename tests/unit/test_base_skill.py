"""单元测试 — Skill 注册机制 (src/skills/base_skill.py)"""

from __future__ import annotations

from typing import Any

import pytest

from src.skills.base_skill import (
    BaseSkill,
    _SKILL_REGISTRY,
    get_skill,
    list_skills,
    register_skill,
)


class TestSkillRegistry:
    """Skill 注册与获取测试"""

    def test_register_and_get(self):
        """测试注册和获取 Skill"""

        @register_skill("test_skill_123")
        class TestSkill(BaseSkill):
            @property
            def name(self) -> str:
                return "test_skill_123"

            @property
            def description(self) -> str:
                return "A test skill"

            async def execute(self, **kwargs: Any) -> Any:
                return "ok"

        assert "test_skill_123" in list_skills()

        skill = get_skill("test_skill_123")
        assert skill.name == "test_skill_123"

        # 清理
        _SKILL_REGISTRY.pop("test_skill_123", None)

    def test_get_nonexistent_skill(self):
        """测试获取不存在的 Skill 抛异常"""
        with pytest.raises(KeyError, match="not_exist"):
            get_skill("not_exist")

    def test_extract_hotel_info_registered(self):
        """验证 extract_hotel_info Skill 已通过装饰器注册"""
        # 导入模块触发装饰器
        import src.skills.extract_hotel_info  # noqa: F401
        assert "extract_hotel_info" in list_skills()

    def test_search_hotels_online_registered(self):
        """验证 search_hotels_online Skill 已通过装饰器注册"""
        import src.skills.search_hotels_online  # noqa: F401
        assert "search_hotels_online" in list_skills()
