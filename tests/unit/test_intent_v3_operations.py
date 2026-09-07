from __future__ import annotations

import pytest

from src.core.types import ParsedIntent
from src.intent_v3.models import IntentKind, IntentSource, RequirementStrength
from src.intent_v3.parser import IntentV3Parser


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("南昌酒店", IntentKind.HOTEL_DISCOVERY),
        ("帮我下单", IntentKind.UNSUPPORTED),
        ("去携程看看", IntentKind.OUTBOUND_REQUEST),
        ("这个信息不对", IntentKind.FEEDBACK),
        ("为什么推荐它", IntentKind.RECOMMENDATION_EXPLAIN),
        ("第二家怎么样", IntentKind.HOTEL_DETAIL),
        ("重来", IntentKind.RESET_CONTEXT),
    ],
)
def test_intent_kind_routing(text, kind):
    result = IntentV3Parser().parse(text, recent_hotel_uids=["h1", "h2"])
    assert result.delta.intent_kind is kind


def test_required_and_preferred_are_not_cross_contaminated():
    result = IntentV3Parser().parse(
        "南昌西站附近，必须有电梯，尽量安静",
        parsed_v2=ParsedIntent(location="南昌西站", parse_source="rule"),
    )
    strengths = {(item.field, item.strength) for item in result.delta.operations}
    assert ("facility", RequirementStrength.REQUIRED) in strengths
    assert ("quiet", RequirementStrength.PREFERRED) in strengths


def test_budget_unset_is_not_filled_back_from_history():
    parser = IntentV3Parser()
    first = parser.parse(
        "南昌300元以内",
        parsed_v2=ParsedIntent(location="南昌", budget_max=300, parse_source="rule"),
    )
    second = parser.parse(
        "不限预算",
        previous=first.effective,
        parsed_v2=ParsedIntent(location="南昌", parse_source="rule"),
        previous_v2=ParsedIntent(location="南昌", budget_max=300),
    )
    assert "budget_max" not in second.effective.slot_values


def test_remove_requirement_is_idempotent():
    parser = IntentV3Parser()
    first = parser.parse("南昌，要早餐", parsed_v2=ParsedIntent(location="南昌"))
    second = parser.parse("早餐不需要了", previous=first.effective)
    third = parser.parse("早餐不需要了", previous=second.effective)
    assert "breakfast" not in second.effective.slot_values.get("facility", [])
    assert second.effective.slot_values == third.effective.slot_values


def test_reference_resolves_only_inside_recent_session_results():
    result = IntentV3Parser().parse("第二家不要了", recent_hotel_uids=["h1", "h2"])
    assert result.delta.referenced_hotel_uid == "h2"
    assert result.effective.slot_values["excluded_hotel_uid"] == ["h2"]


def test_missing_reference_requires_clarification():
    result = IntentV3Parser().parse("第二家不要了", recent_hotel_uids=[])
    assert result.delta.needs_clarification is True
    assert result.delta.clarify_reason == "ambiguous_reference"


def test_profile_brand_remains_soft_and_traceable():
    result = IntentV3Parser().parse(
        "南昌酒店",
        parsed_v2=ParsedIntent(location="南昌", brand_preference=["亚朵"]),
        merge_sources={"location": "current_query", "brand_preference": "user_profile"},
    )
    profile_items = [
        item for item in result.effective.soft_preference_candidates if item.field == "brand"
    ]
    assert profile_items
    assert profile_items[0].source is IntentSource.EXPLICIT_USER_PROFILE
    assert not result.effective.hard_requirement_candidates


def test_same_turn_required_and_excluded_is_preserved_for_conflict_detection():
    result = IntentV3Parser().parse(
        "南昌，只住亚朵，不要亚朵",
        parsed_v2=ParsedIntent(location="南昌", parse_source="rule"),
    )
    brand_strengths = {
        item.strength
        for item in result.delta.operations
        if item.field == "brand" and item.value == "atour"
    }
    assert brand_strengths == {RequirementStrength.REQUIRED, RequirementStrength.EXCLUDED}


def test_inherited_hard_constraint_changes_provenance_to_session():
    parser = IntentV3Parser()
    first = parser.parse("必须有电梯")
    second = parser.parse("再加早餐", previous=first.effective)
    elevator = next(
        item for item in second.effective.hard_requirement_candidates if item.value == "elevator"
    )
    assert elevator.source is IntentSource.SESSION_INTENT
