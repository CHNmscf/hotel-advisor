"""单元测试 — V2 规则意图解析"""

from __future__ import annotations

from datetime import date

from src.core.types import ParsedIntent
from src.skills.intent_rules import merge_intents, parse_intent_rule


TODAY = date(2026, 5, 27)


def test_location_and_budget_without_dates():
    result = parse_intent_rule("南昌200元酒店", today=TODAY)
    assert result.matched is True
    assert result.intent.location == "南昌"
    assert result.intent.budget_max == 200
    assert result.intent.is_complete is True
    assert result.intent.can_prepare_dated_outbound_link is False


def test_complete_rule_intent():
    result = parse_intent_rule("南昌今天住一晚200以内", today=TODAY)
    intent = result.intent
    assert intent.location == "南昌"
    assert intent.check_in == "2026-05-27"
    assert intent.nights == 1
    assert intent.check_out == "2026-05-28"
    assert intent.budget_max == 200
    assert intent.parse_source == "rule"


def test_short_answer_today_merges_history():
    previous = ParsedIntent(location="南昌", budget_max=200)
    current = parse_intent_rule("今天", today=TODAY)
    merged = merge_intents(previous, current.intent)
    assert merged.location == "南昌"
    assert merged.budget_max == 200
    assert merged.check_in == "2026-05-27"


def test_short_answer_nights_derives_checkout():
    previous = ParsedIntent(location="南昌", check_in="2026-05-27", budget_max=200)
    current = parse_intent_rule("住一晚", today=TODAY)
    merged = merge_intents(previous, current.intent)
    assert merged.nights == 1
    assert merged.check_out == "2026-05-28"


def test_clear_budget():
    previous = ParsedIntent(location="南昌", check_in="2026-05-27", nights=1, budget_max=300)
    current = parse_intent_rule("不限预算", today=TODAY)
    merged = merge_intents(previous, current.intent, clear_budget=current.clear_budget)
    assert merged.budget_min is None
    assert merged.budget_max is None


def test_remove_breakfast_requirement():
    previous = ParsedIntent(
        location="南昌",
        check_in="2026-05-27",
        nights=1,
        extra_requirements=["含早", "近地铁"],
    )
    current = parse_intent_rule("不要含早", today=TODAY)
    merged = merge_intents(
        previous,
        current.intent,
        remove_requirements=current.remove_requirements,
    )
    assert "含早" not in merged.extra_requirements
    assert "近地铁" in merged.extra_requirements
