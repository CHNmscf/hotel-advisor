from __future__ import annotations

from src.constraints.compiler import ConstraintCompiler
from src.constraints.gate import ConstraintGate
from src.core.types import Hotel, ParsedIntent
from src.harness.replay import policy_digest
from src.intent_v3.parser import IntentV3Parser


def test_exact_policy_replay_is_deterministic_for_fixed_facts():
    parser = IntentV3Parser()
    hotels = [
        Hotel(id="h1", name="南昌A酒店", city="南昌", tags=["有电梯"]),
        Hotel(id="h2", name="南昌B酒店", city="南昌", tags=["无电梯"]),
    ]

    def execute():
        intent = parser.parse(
            "南昌，必须有电梯",
            parsed_v2=ParsedIntent(location="南昌", parse_source="rule"),
        ).effective
        compilation = ConstraintCompiler().compile(intent)
        decisions = ConstraintGate().evaluate_candidates(hotels, compilation)[2]
        return {"intent": intent, "constraints": compilation, "eligibility": decisions}

    assert policy_digest(execute()) == policy_digest(execute())


def test_re_evaluation_changes_digest_without_overwriting_original():
    parser = IntentV3Parser()
    original = parser.parse("尽量安静").effective
    changed = parser.parse("必须安静").effective
    original_digest = policy_digest(original)
    assert policy_digest(changed) != original_digest
    assert policy_digest(original) == original_digest
