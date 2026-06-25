"""酒店意图 V2 高置信规则解析器。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from src.core.types import ParsedIntent, TravelScenario
from src.skills.date_resolver import resolve_hotel_dates

_CITIES = [
    "北京",
    "上海",
    "广州",
    "深圳",
    "杭州",
    "成都",
    "南昌",
    "武汉",
    "西安",
    "长沙",
    "南京",
    "苏州",
    "重庆",
    "厦门",
    "青岛",
    "天津",
]

_REQUIREMENT_ALIASES = {
    "含早": "含早",
    "含早餐": "含早",
    "要含早": "含早",
    "近地铁": "近地铁",
    "地铁": "近地铁",
    "免费停车": "免费停车",
    "停车": "免费停车",
    "江景": "江景",
    "安静": "安静",
}


@dataclass(frozen=True)
class RuleParseResult:
    """规则解析结果，以及清空/移除字段等显式合并操作。"""

    matched: bool
    intent: ParsedIntent | None = None
    clear_budget: bool = False
    remove_requirements: list[str] = field(default_factory=list)


def parse_intent_rule(user_input: str, today: date | None = None) -> RuleParseResult:
    """不调用 LLM，解析高置信中文酒店需求槽位。"""

    text = user_input.strip()
    if not text:
        return RuleParseResult(matched=False)

    clear_budget = bool(re.search(r"不限预算|预算不限|不管价格", text))
    remove_requirements = _requirements_to_remove(text)

    location = _extract_location(text)
    dates = resolve_hotel_dates(text, today=today)
    budget_min, budget_max = _extract_budget(text)
    scenario = _extract_scenario(text)
    extra_requirements = _extract_extra_requirements(text, remove_requirements)

    matched = any(
        value not in (None, [], TravelScenario.UNKNOWN)
        for value in [
            location,
            dates.check_in,
            dates.check_out,
            dates.nights,
            budget_min,
            budget_max,
            scenario,
            extra_requirements,
        ]
    ) or clear_budget or bool(remove_requirements)

    if not matched:
        return RuleParseResult(matched=False)

    return RuleParseResult(
        matched=True,
        intent=ParsedIntent(
            location=location,
            check_in=dates.check_in,
            check_out=dates.check_out,
            nights=dates.nights,
            budget_min=budget_min,
            budget_max=budget_max,
            scenario=scenario,
            extra_requirements=extra_requirements,
            parse_source="rule",
            date_source="user_input" if dates.check_in or dates.check_out or dates.nights else "unknown",
        ),
        clear_budget=clear_budget,
        remove_requirements=remove_requirements,
    )


def merge_intents(
    previous: ParsedIntent | None,
    current: ParsedIntent | None,
    *,
    clear_budget: bool = False,
    remove_requirements: list[str] | None = None,
) -> ParsedIntent | None:
    """按 V2 多轮策略合并历史 intent 和本轮解析结果。"""

    if not previous and not current:
        return None
    if not previous:
        merged = current.model_copy(deep=True) if current else None
    elif not current:
        merged = previous.model_copy(deep=True)
    else:
        data = previous.model_dump()
        for field_name, value in current.model_dump().items():
            if field_name == "extra_requirements":
                continue
            if field_name == "date_source":
                if value and value != "unknown":
                    data[field_name] = value
                continue
            if field_name in {"exclude_hourly_room", "price_mode", "intent_kind", "parse_source"}:
                data[field_name] = value
                continue
            if value is not None:
                data[field_name] = value

        extras = list(previous.extra_requirements)
        for req in current.extra_requirements:
            if req not in extras:
                extras.append(req)
        data["extra_requirements"] = extras
        merged = ParsedIntent(**data)

    if not merged:
        return None

    data = merged.model_dump()
    if clear_budget:
        data["budget_min"] = None
        data["budget_max"] = None
    for req in remove_requirements or []:
        data["extra_requirements"] = [
            item for item in data.get("extra_requirements", []) if item != req
        ]

    merged = ParsedIntent(**data)
    if merged.check_in and merged.nights:
        data = merged.model_dump()
        from src.skills.date_resolver import derive_check_out

        data["check_out"] = derive_check_out(merged.check_in, merged.nights)
        merged = ParsedIntent(**data)

    if previous or (current and current.parse_source in {"rule", "llm"}):
        merged = merged.model_copy(update={"parse_source": "merged" if previous else current.parse_source})
    return merged


def missing_fields(intent: ParsedIntent | None) -> list[str]:
    """按 V2 追问优先级返回缺失字段。"""

    if not intent or not intent.location:
        return ["location"]
    if not intent.check_in:
        return ["check_in"]
    if not intent.check_out and not intent.nights:
        return ["check_out"]
    return []


def clarify_question_for(fields: list[str]) -> str:
    """根据首个缺失字段返回 SPEC 指定追问话术。"""

    first = fields[0] if fields else "location"
    if first == "location":
        return "请问您打算在哪个城市或区域入住？"
    if first == "check_in":
        return "请问您计划哪天入住？"
    return "请问您住几晚，或哪天离店？"


def _extract_location(text: str) -> str | None:
    for city in sorted(_CITIES, key=len, reverse=True):
        if city not in text:
            continue
        landmark = re.search(
            re.escape(city) + r"([\u4e00-\u9fa5A-Za-z0-9]{1,12}(?:附近|广场|商圈|景区|机场|车站|火车站|地铁站))",
            text,
        )
        if landmark:
            return city + landmark.group(1)
        return city
    return None


def _extract_budget(text: str) -> tuple[float | None, float | None]:
    if re.search(r"不限预算|预算不限|不管价格", text):
        return None, None

    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:到|-|~)\s*(\d+(?:\.\d+)?)", text)
    if match:
        first = float(match.group(1))
        second = float(match.group(2))
        return min(first, second), max(first, second)

    match = re.search(r"(?:不超过|预算)?\s*(\d+(?:\.\d+)?)\s*(?:元)?\s*(?:以内|以下)", text)
    if match:
        return None, float(match.group(1))

    match = re.search(r"预算\s*(\d+(?:\.\d+)?)", text)
    if match:
        return None, float(match.group(1))

    match = re.search(r"(\d+(?:\.\d+)?)\s*元(?:酒店|宾馆|住宿)?", text)
    if match:
        return None, float(match.group(1))

    return None, None


def _extract_scenario(text: str) -> TravelScenario:
    if "出差" in text or "商务" in text:
        return TravelScenario.BUSINESS
    if "亲子" in text or "带孩子" in text:
        return TravelScenario.FAMILY
    if "情侣" in text or "约会" in text:
        return TravelScenario.COUPLE
    if "便宜" in text or "性价比" in text:
        return TravelScenario.BUDGET
    return TravelScenario.UNKNOWN


def _extract_extra_requirements(text: str, removed: list[str]) -> list[str]:
    reqs: list[str] = []
    for needle, normalized in _REQUIREMENT_ALIASES.items():
        if needle in text and normalized not in removed and normalized not in reqs:
            reqs.append(normalized)
    return reqs


def _requirements_to_remove(text: str) -> list[str]:
    removed: list[str] = []
    if re.search(r"不要早餐|不要含早|不需要含早", text):
        removed.append("含早")
    if "不要近地铁" in text:
        removed.append("近地铁")
    return removed
