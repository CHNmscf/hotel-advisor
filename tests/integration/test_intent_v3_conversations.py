from __future__ import annotations

from src.constraints.compiler import ConstraintCompiler
from src.core.types import ParsedIntent
from src.intent_v3.models import IntentKind, IntentSource, RequirementStrength
from src.intent_v3.parser import IntentV3Parser


def test_six_turn_conversation_preserves_and_removes_exact_fields():
    parser = IntentV3Parser()
    turn1 = parser.parse(
        "南昌西站附近",
        parsed_v2=ParsedIntent(location="南昌西站", parse_source="rule"),
    )
    turn2 = parser.parse("必须有电梯", previous=turn1.effective)
    turn3 = parser.parse("最好有早餐", previous=turn2.effective)
    turn4 = parser.parse("早餐不需要了", previous=turn3.effective)
    turn5 = parser.parse("尽量安静", previous=turn4.effective)
    turn6 = parser.parse("预算不限", previous=turn5.effective)

    assert turn6.effective.slot_values["location"] == "南昌西站"
    assert "breakfast" not in turn6.effective.slot_values.get("facility", [])
    assert "budget_max" not in turn6.effective.slot_values
    elevator = next(
        item for item in turn6.effective.hard_requirement_candidates if item.value == "elevator"
    )
    quiet = next(
        item for item in turn6.effective.soft_preference_candidates if item.field == "quiet"
    )
    assert elevator.source is IntentSource.SESSION_INTENT
    assert quiet.strength is RequirementStrength.PREFERRED


def test_profile_preference_then_current_exclusion():
    parser = IntentV3Parser()
    first = parser.parse(
        "南昌酒店",
        parsed_v2=ParsedIntent(location="南昌", brand_preference=["atour"]),
        merge_sources={"location": "current_query", "brand_preference": "user_profile"},
    )
    second = parser.parse("这次不要亚朵", previous=first.effective)
    assert not any(item.value == "atour" for item in second.effective.hard_requirement_candidates)
    exclusion = next(
        item for item in second.effective.exclusion_candidates if item.value == "atour"
    )
    assert exclusion.source is IntentSource.CURRENT_USER_INPUT


def test_rank_reference_then_exclusion_is_stable():
    parser = IntentV3Parser()
    first = parser.parse("第二家怎么样", recent_hotel_uids=["h1", "h2", "h3"])
    second = parser.parse(
        "不要它，换一个装修新的",
        previous=first.effective,
        recent_hotel_uids=["h1", "h2", "h3"],
    )
    assert first.delta.referenced_hotel_uid == "h2"
    assert second.effective.referenced_hotel_uid == "h2"
    assert second.effective.slot_values["excluded_hotel_uid"] == ["h2"]
    renovation = next(
        item
        for item in second.effective.soft_preference_candidates
        if item.field == "renovation_recency"
    )
    assert renovation.value == "recent"


def test_reset_clears_session_but_retains_profile_soft_preference():
    parser = IntentV3Parser()
    first = parser.parse(
        "南昌酒店",
        parsed_v2=ParsedIntent(location="南昌", brand_preference=["atour"]),
        merge_sources={"location": "current_query", "brand_preference": "user_profile"},
    )
    second = parser.parse("必须有电梯", previous=first.effective)
    reset = parser.parse("重来", previous=second.effective)
    assert reset.delta.intent_kind is IntentKind.RESET_CONTEXT
    assert "location" not in reset.effective.slot_values
    assert reset.effective.slot_values["brand"] == ["atour"]
    assert reset.effective.hard_requirement_candidates == []


def test_conflict_is_detected_after_multi_turn_only_when_both_current_requirements_exist():
    parser = IntentV3Parser()
    first = parser.parse("只住亚朵")
    # A later explicit exclusion overrides inherited session state, so it is not a stale conflict.
    second = parser.parse("这次不要亚朵", previous=first.effective)
    assert ConstraintCompiler().compile(second.effective).status == "executable"
    # A contradiction inside the same user turn is a real conflict.
    same_turn = parser.parse("只住亚朵，但不要亚朵")
    assert ConstraintCompiler().compile(same_turn.effective).status == "constraint_conflict"
