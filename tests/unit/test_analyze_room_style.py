"""单元测试 — 房间风格分析 Skill (src/skills/analyze_room_style.py)"""

from __future__ import annotations

import json

import pytest

from src.core.types import Hotel
from src.libs.llm.base_llm import BaseVisionLLM
from src.skills.analyze_room_style import AnalyzeRoomStyle


class MockVisionLLM(BaseVisionLLM):
    """Mock Vision LLM"""

    def __init__(self, response: dict | None = None) -> None:
        self._response = response or {
            "style_tags": ["现代简约", "明亮"],
            "cleanliness": 8.5,
            "description": "房间宽敞明亮，现代简约风格装修，落地窗可看城市景观。",
            "highlights": ["落地窗", "城市景观"],
        }

    async def analyze_image(self, image_url, prompt, *, model=None) -> str:
        return json.dumps(self._response, ensure_ascii=False)

    async def analyze_images(self, image_urls, prompt, *, model=None) -> str:
        return json.dumps(self._response, ensure_ascii=False)


class TestAnalyzeRoomStyle:

    @pytest.mark.asyncio
    async def test_matching_style(self):
        """用户偏好匹配风格标签时高分"""
        hotel = Hotel(
            id="h1",
            name="Test Hotel",
            image_urls=["https://example.com/room.jpg"],
        )
        skill = AnalyzeRoomStyle(vision_llm=MockVisionLLM())
        result = await skill.execute(hotel=hotel, style_preference="现代简约")

        assert result["visual_score"] > 70
        assert "现代简约" in result["analysis"].style_tags

    @pytest.mark.asyncio
    async def test_no_images_fallback(self):
        """无图片时给默认分"""
        hotel = Hotel(id="h2", name="No Image Hotel")
        skill = AnalyzeRoomStyle(vision_llm=MockVisionLLM())
        result = await skill.execute(hotel=hotel)

        assert result["visual_score"] == 50.0
        assert result["analysis"].description == "暂无房间图片"

    @pytest.mark.asyncio
    async def test_no_preference_medium_score(self):
        """无偏好时给中间分"""
        hotel = Hotel(
            id="h3",
            name="Test Hotel",
            image_urls=["https://example.com/room.jpg"],
        )
        skill = AnalyzeRoomStyle(vision_llm=MockVisionLLM())
        result = await skill.execute(hotel=hotel, style_preference="")

        # 中间分区间
        assert 40 <= result["visual_score"] <= 80

    @pytest.mark.asyncio
    async def test_multiple_images(self):
        """多张图片分析"""
        hotel = Hotel(
            id="h4",
            name="Multi Img Hotel",
            image_urls=[
                "https://example.com/room1.jpg",
                "https://example.com/room2.jpg",
                "https://example.com/room3.jpg",
            ],
        )
        skill = AnalyzeRoomStyle(vision_llm=MockVisionLLM())
        result = await skill.execute(hotel=hotel, style_preference="现代简约")

        assert result["visual_score"] > 0
        assert result["analysis"].style_tags

    @pytest.mark.asyncio
    async def test_compute_match_high_cleanliness(self):
        """高整洁度 + 风格匹配 = 高分"""
        skill = AnalyzeRoomStyle()
        score = skill._compute_match(["豪华", "商务"], "商务", 9.0)
        assert score >= 90.0

    @pytest.mark.asyncio
    async def test_compute_match_low_cleanliness(self):
        """低整洁度 = 低分"""
        skill = AnalyzeRoomStyle()
        score = skill._compute_match(["温馨"], "温馨", 2.0)
        assert score < 80.0
