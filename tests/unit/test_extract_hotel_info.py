"""单元测试 — 意图解析 Skill (src/skills/extract_hotel_info.py)

使用 Mock LLM 隔离外部 API 调用。
"""

from __future__ import annotations

import json

import pytest

from src.core.settings import PROJECT_ROOT
from src.core.types import TravelScenario
from src.libs.llm.base_llm import BaseLLM
from src.skills.extract_hotel_info import ExtractHotelInfo


class MockLLM(BaseLLM):
    """Mock LLM — 返回预设的 JSON 响应"""

    def __init__(self, response: str) -> None:
        self._response = response

    async def chat(self, messages, *, model=None, temperature=None, max_tokens=None) -> str:
        return self._response

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * 10 for _ in texts]


class TestExtractHotelInfo:
    """意图解析 Skill 测试"""

    @pytest.mark.asyncio
    async def test_complete_intent(self):
        """测试完整约束提取"""
        mock_response = json.dumps({
            "location": "上海外滩",
            "check_in": "2026-06-01",
            "nights": 1,
            "budget_max": 500,
            "style_preference": "现代简约",
            "scenario": "leisure",
            "extra_requirements": ["含早餐"],
        })
        skill = ExtractHotelInfo(llm=MockLLM(mock_response))
        result = await skill.execute(user_input="帮我解析这段复杂酒店需求")

        assert result["needs_clarification"] is False
        intent = result["parsed_intent"]
        assert intent.location == "上海外滩"
        assert intent.check_in == "2026-06-01"
        assert intent.check_out == "2026-06-02"
        assert intent.budget_max == 500
        assert intent.style_preference == "现代简约"
        assert intent.scenario == TravelScenario.LEISURE

    @pytest.mark.asyncio
    async def test_missing_location_triggers_clarification(self):
        """测试缺少地点时触发追问"""
        mock_response = json.dumps({
            "location": None,
            "check_in": "2026-06-01",
            "nights": 1,
            "budget_max": 500,
            "style_preference": "温馨",
        })
        skill = ExtractHotelInfo(llm=MockLLM(mock_response))
        result = await skill.execute(user_input="帮我找个温馨的酒店500以内")

        assert result["needs_clarification"] is True
        assert result["clarify_question"] is not None
        assert "location" in result["clarify_question"].missing_fields

    @pytest.mark.asyncio
    async def test_llm_returns_needs_clarification(self):
        """测试 LLM 主动要求追问"""
        mock_response = json.dumps({
            "needs_clarification": True,
            "missing_fields": ["location", "budget_max"],
            "clarify_question": "请问您想去哪个城市？预算范围是多少？",
        })
        skill = ExtractHotelInfo(llm=MockLLM(mock_response))
        result = await skill.execute(user_input="帮我找个好酒店")

        assert result["needs_clarification"] is True
        assert "location" in result["clarify_question"].missing_fields

    @pytest.mark.asyncio
    async def test_malformed_json_fallback(self):
        """测试 LLM 返回非法 JSON 时的降级"""
        skill = ExtractHotelInfo(llm=MockLLM("这不是一个 JSON"))
        result = await skill.execute(user_input="随便找个酒店")

        assert result["needs_clarification"] is True
        assert result["parsed_intent"] is None

    @pytest.mark.asyncio
    async def test_markdown_wrapped_json(self):
        """测试 LLM 用 markdown 代码块包裹 JSON"""
        inner = json.dumps({
            "location": "杭州西湖",
            "check_in": "2026-06-01",
            "nights": 1,
            "budget_max": 600,
            "scenario": "couple",
        })
        mock_response = f"```json\n{inner}\n```"
        skill = ExtractHotelInfo(llm=MockLLM(mock_response))
        result = await skill.execute(user_input="复杂偏好描述")

        assert result["needs_clarification"] is False
        assert result["parsed_intent"].location == "杭州西湖"
        assert result["parsed_intent"].scenario == TravelScenario.COUPLE

    @pytest.mark.asyncio
    async def test_business_scenario(self):
        """测试商务场景识别"""
        mock_response = json.dumps({
            "location": "北京国贸",
            "check_in": "2026-06-01",
            "nights": 1,
            "budget_max": 800,
            "scenario": "business",
            "extra_requirements": ["交通便利", "可开发票"],
        })
        skill = ExtractHotelInfo(llm=MockLLM(mock_response))
        result = await skill.execute(user_input="复杂差旅需求")

        intent = result["parsed_intent"]
        assert intent.scenario == TravelScenario.BUSINESS
        assert "交通便利" in intent.extra_requirements

    @pytest.mark.asyncio
    async def test_rule_complete_intent_skips_llm(self):
        """规则完整命中不调用 LLM"""
        skill = ExtractHotelInfo(llm=MockLLM("这不是 JSON"))
        result = await skill.execute(user_input="南昌今天住一晚200以内")

        assert result["needs_clarification"] is False
        assert result["parsed_intent"].location == "南昌"
        assert result["parsed_intent"].nights == 1

    @pytest.mark.asyncio
    async def test_invalid_date_is_dropped_and_clarified(self):
        """非法日期字段丢弃后追问日期"""
        mock_response = json.dumps({
            "location": "南昌",
            "check_in": "2026/06/01",
            "nights": 1,
        })
        skill = ExtractHotelInfo(llm=MockLLM(mock_response))
        result = await skill.execute(user_input="复杂日期需求")

        assert result["needs_clarification"] is True
        assert "check_in" in result["clarify_question"].missing_fields

    @pytest.mark.asyncio
    async def test_invalid_enums_fall_back_to_defaults(self):
        """非法枚举值不进入 ParsedIntent"""
        mock_response = json.dumps({
            "location": "南昌",
            "check_in": "2026-06-01",
            "nights": 1,
            "price_mode": "hourly",
            "intent_kind": "ticket_search",
        })
        skill = ExtractHotelInfo(llm=MockLLM(mock_response))
        result = await skill.execute(user_input="复杂模型输出")

        intent = result["parsed_intent"]
        assert intent.price_mode == "overnight_only"
        assert intent.intent_kind == "hotel_search"
        assert intent.parse_source == "llm"


def test_intent_prompt_contains_v2_contract():
    """Prompt 模板必须包含 V2 严格输出约束"""
    prompt = (PROJECT_ROOT / "config" / "prompts" / "intent_parsing.txt").read_text(
        encoding="utf-8"
    )

    assert "日期上下文" in prompt
    assert "price_mode" in prompt
    assert "parse_source" in prompt
    assert "不允许凭空补地点、入住日期、离店日期、入住晚数、预算、人数或房间数" in prompt
    assert "不要输出 Markdown、解释文字、多个 JSON 对象或注释" in prompt
    assert "禁止输出示例" in prompt
