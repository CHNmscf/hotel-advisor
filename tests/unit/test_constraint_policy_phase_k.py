from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.constraints.compiler import ConstraintCompiler
from src.constraints.evaluator import ConstraintEvaluator
from src.constraints.gate import ConstraintGate
from src.constraints.models import (
    Constraint,
    ConstraintFact,
    ConstraintKind,
    ConstraintOperator,
    UnknownPolicy,
)
from src.core.types import Hotel, ParsedIntent
from src.intent_v3.parser import IntentV3Parser


def _constraint(operator, expected, *, kind="required"):
    return Constraint(
        constraint_id="c1",
        kind=kind,
        field="test",
        operator=operator,
        expected=expected,
        source="current_user_input",
        source_confidence=1,
        unknown_policy=UnknownPolicy.EXCLUDE_FROM_MAIN,
        fact_type="test",
        capability="hotel_uid",
    )


@pytest.mark.parametrize(
    ("operator", "actual", "expected", "status"),
    [
        ("eq", "a", "a", "satisfied"),
        ("ne", "a", "b", "satisfied"),
        ("in", "a", ["a", "b"], "satisfied"),
        ("not_in", "c", ["a", "b"], "satisfied"),
        ("contains", ["elevator"], "elevator", "satisfied"),
        ("not_contains", ["breakfast"], "elevator", "satisfied"),
        ("gte", 80, 60, "satisfied"),
        ("lte", 40, 60, "satisfied"),
        ("between", 50, [40, 60], "satisfied"),
        ("eq", "a", "b", "violated"),
    ],
)
def test_all_constraint_operators(operator, actual, expected, status):
    fact = ConstraintFact(
        hotel_uid="h1",
        fact_type="test",
        value=actual,
        confidence=1,
        status="known",
        source_type="manual",
    )
    result = ConstraintEvaluator().evaluate(_constraint(operator, expected), fact)
    assert result.status == status


def test_excluded_predicate_is_inverted():
    fact = ConstraintFact(
        hotel_uid="h1",
        fact_type="test",
        value="apartment",
        confidence=1,
        status="known",
        source_type="catalog",
    )
    result = ConstraintEvaluator().evaluate(
        _constraint(ConstraintOperator.EQ, "apartment", kind=ConstraintKind.EXCLUDED), fact
    )
    assert result.status == "violated"


def test_unknown_and_stale_never_become_satisfied():
    unknown = ConstraintFact(hotel_uid="h1", fact_type="test")
    stale = ConstraintFact(
        hotel_uid="h1",
        fact_type="test",
        value=True,
        confidence=1,
        status="known",
        source_type="manual",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    evaluator = ConstraintEvaluator()
    constraint = _constraint("eq", True)
    assert evaluator.evaluate(constraint, unknown).status == "unknown"
    assert evaluator.evaluate(constraint, stale).status == "unknown"


def test_compiler_reports_live_price_gap_without_fake_constraint():
    parsed = ParsedIntent(location="南昌", budget_max=300, parse_source="rule")
    intent = IntentV3Parser().parse("南昌300以内", parsed_v2=parsed).effective
    compiled = ConstraintCompiler().compile(intent)
    assert "live_price_unavailable" in compiled.capability_gaps
    assert all(item.capability != "live_price" for item in compiled.constraints)


def test_hard_live_price_request_is_unsupported():
    parsed = ParsedIntent(location="南昌", budget_max=300, parse_source="rule")
    intent = IntentV3Parser().parse("南昌，必须300以内", parsed_v2=parsed).effective
    compiled = ConstraintCompiler().compile(intent)
    assert compiled.status == "unsupported_capability"


def test_required_and_excluded_same_brand_conflicts():
    intent = (
        IntentV3Parser()
        .parse(
            "南昌，只住亚朵，不要亚朵",
            parsed_v2=ParsedIntent(location="南昌", parse_source="rule"),
        )
        .effective
    )
    compiled = ConstraintCompiler().compile(intent)
    assert compiled.status == "constraint_conflict"
    assert len(compiled.conflicts) == 1


def test_other_launch_city_is_blocked():
    intent = (
        IntentV3Parser()
        .parse("杭州酒店", parsed_v2=ParsedIntent(location="杭州", parse_source="rule"))
        .effective
    )
    compiled = ConstraintCompiler().compile(intent)
    assert compiled.status == "unsupported_scope"


def test_gate_separates_eligible_unverified_and_ineligible():
    intent = (
        IntentV3Parser()
        .parse(
            "南昌，必须有电梯",
            parsed_v2=ParsedIntent(location="南昌", parse_source="rule"),
        )
        .effective
    )
    compiled = ConstraintCompiler().compile(intent)
    hotels = [
        Hotel(id="ok", name="南昌A酒店", city="南昌", tags=["有电梯"]),
        Hotel(id="unknown", name="南昌B酒店", city="南昌"),
        Hotel(id="bad", name="南昌C酒店", city="南昌", tags=["无电梯"]),
    ]
    eligible, unverified, decisions = ConstraintGate().evaluate_candidates(hotels, compiled)
    assert [item.id for item in eligible] == ["ok"]
    assert [item.id for item in unverified] == ["unknown"]
    assert {item.hotel_uid: item.eligibility for item in decisions} == {
        "ok": "eligible",
        "unknown": "unverified",
        "bad": "ineligible",
    }


def test_modern_style_is_not_proof_of_recent_renovation():
    intent = IntentV3Parser().parse("必须新装修").effective
    compiled = ConstraintCompiler().compile(intent)
    from src.core.types import VisualAssessment

    hotel = Hotel(id="h1", name="现代酒店", city="南昌")
    visual = VisualAssessment(
        assessment_id="v1",
        hotel_uid="h1",
        style_classification="modern",
        visual_confidence=0.9,
    )
    _, unverified, decisions = ConstraintGate().evaluate_candidates(
        [hotel], compiled, visuals={"h1": visual}
    )
    assert unverified == [hotel]
    assert decisions[0].eligibility == "unverified"


def test_adding_hard_constraint_cannot_increase_eligible_count():
    hotels = [
        Hotel(id=f"h{i}", name=f"南昌{i}酒店", city="南昌", tags=tags)
        for i, tags in enumerate((["有电梯"], [], ["无电梯"], ["有电梯", "含早"]))
    ]
    base = IntentV3Parser().parse("南昌酒店", parsed_v2=ParsedIntent(location="南昌")).effective
    strict = (
        IntentV3Parser()
        .parse("必须有电梯", previous=base, parsed_v2=ParsedIntent(location="南昌"))
        .effective
    )
    base_count = len(
        ConstraintGate().evaluate_candidates(hotels, ConstraintCompiler().compile(base))[0]
    )
    strict_count = len(
        ConstraintGate().evaluate_candidates(hotels, ConstraintCompiler().compile(strict))[0]
    )
    assert strict_count <= base_count
