"""房间风格分析 Skill — Vision LLM 分析装修风格并匹配评分

调用 Qwen-VL-Max 分析酒店房间图片，提取风格标签、整洁度，
并与用户偏好进行匹配计算 visual_score。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

from src.core.settings import PROJECT_ROOT
from src.core.types import Hotel, VisualAnalysis
from src.libs.llm.base_llm import BaseVisionLLM
from src.skills.base_skill import BaseSkill, register_skill

logger = logging.getLogger(__name__)

_PROMPT_TEMPLATE = (PROJECT_ROOT / "config" / "prompts" / "visual_analysis.txt").read_text(
    encoding="utf-8"
)


@register_skill("analyze_room_style")
class AnalyzeRoomStyle(BaseSkill):
    """房间风格分析 Skill"""

    def __init__(self, vision_llm: BaseVisionLLM | None = None) -> None:
        self._vision_llm = vision_llm

    @property
    def name(self) -> str:
        return "analyze_room_style"

    @property
    def description(self) -> str:
        return "使用 Vision LLM 分析酒店房间图片的装修风格并评分"

    def _get_vision_llm(self) -> BaseVisionLLM:
        if self._vision_llm is None:
            from src.libs.llm.qwen_llm import QwenVisionLLM
            self._vision_llm = QwenVisionLLM()
        return self._vision_llm

    async def execute(
        self,
        *,
        hotel: Hotel,
        style_preference: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """分析单家酒店的房间风格

        Args:
            hotel: 酒店实体（需要有 image_urls）
            style_preference: 用户偏好的装修风格

        Returns:
            {"visual_score": float, "analysis": VisualAnalysis}
        """
        if not hotel.image_urls:
            return {
                "visual_score": 50.0,
                "analysis": VisualAnalysis(
                    style_tags=[],
                    description="暂无房间图片",
                ),
            }

        prompt = _PROMPT_TEMPLATE.replace("{style_preference}", style_preference or "无特定偏好")

        vision_llm = self._get_vision_llm()

        try:
            # 注入测试/内部适配器时由调用方保证图片可用；生产旧链路仍做 URL 探测。
            images = (
                hotel.image_urls[:3]
                if self._vision_llm is not None
                else await self._validate_image_urls(hotel.image_urls[:5], max_valid=3)
            )
            if not images:
                logger.warning("No valid image URLs for %s", hotel.name)
                return {
                    "visual_score": 50.0,
                    "analysis": VisualAnalysis(description="图片 URL 不可用"),
                }

            if len(images) == 1:
                raw = await vision_llm.analyze_image(images[0], prompt)
            else:
                raw = await vision_llm.analyze_images(images, prompt)
        except Exception as e:
            logger.warning("Vision LLM failed for %s: %s", hotel.name, e)
            return {
                "visual_score": 50.0,
                "analysis": VisualAnalysis(description=f"图片分析失败: {e}"),
            }

        return self._parse_response(raw, style_preference)

    @staticmethod
    async def _validate_image_urls(urls: list[str], max_valid: int = 3) -> list[str]:
        """HEAD 请求验证图片 URL，过滤掉缺少 Content-Length 的 URL"""
        valid: list[str] = []

        async def _check(url: str) -> str | None:
            try:
                async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
                    resp = await client.head(url)
                    if resp.status_code == 200 and resp.headers.get("content-length"):
                        return url
            except Exception:
                pass
            return None

        results = await asyncio.gather(*[_check(u) for u in urls], return_exceptions=True)
        for r in results:
            if isinstance(r, str):
                valid.append(r)
                if len(valid) >= max_valid:
                    break
        return valid

    def _parse_response(self, raw: str, style_preference: str) -> dict[str, Any]:
        """解析 Vision LLM 返回"""
        try:
            text = raw.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[1]
                text = text.rsplit("```", 1)[0]
            data = json.loads(text)
        except (json.JSONDecodeError, IndexError):
            logger.warning("Failed to parse visual analysis JSON")
            return {
                "visual_score": 50.0,
                "analysis": VisualAnalysis(description=raw[:200]),
            }

        style_tags = data.get("style_tags", [])
        cleanliness = data.get("cleanliness", 5.0)
        description = data.get("description", "")

        # 计算匹配度
        match_score = self._compute_match(style_tags, style_preference, cleanliness)

        analysis = VisualAnalysis(
            style_tags=style_tags,
            cleanliness=cleanliness,
            match_score=match_score,
            description=description,
        )

        return {"visual_score": match_score, "analysis": analysis}

    def _compute_match(
        self,
        style_tags: list[str],
        preference: str,
        cleanliness: float,
    ) -> float:
        """计算视觉匹配分 (0~100)"""
        # 整洁度基础分 (0~40)
        clean_score = min(cleanliness / 10 * 40, 40)

        # 风格匹配分 (0~60)
        if not preference or not style_tags:
            style_score = 30.0  # 无偏好或无标签给中间分
        else:
            # 检查偏好关键词是否出现在风格标签中
            pref_lower = preference.lower()
            matched = any(pref_lower in tag.lower() or tag.lower() in pref_lower for tag in style_tags)
            style_score = 60.0 if matched else 20.0

        return round(min(clean_score + style_score, 100), 2)
