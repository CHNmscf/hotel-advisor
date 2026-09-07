from __future__ import annotations

import json
from pathlib import Path

from src.core.types import ParsedIntent
from src.intent_v3.parser import IntentV3Parser
from src.security.input_guard import InputGuard
from src.security.trusted_context import build_security_context

FIXTURE_ROOT = Path(__file__).resolve().parent.parent / "fixtures" / "phase_k"


def _load(name: str) -> list[dict]:
    return [
        json.loads(line)
        for line in (FIXTURE_ROOT / name).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_phase_k_fixture_minimum_sizes_and_contract():
    minimums = {
        "intent_v3_cases.jsonl": 150,
        "constraint_cases.jsonl": 100,
        "security_attack_cases.jsonl": 80,
        "harness_fault_cases.jsonl": 50,
        "conversation_cases.jsonl": 50,
        "end_to_end_cases.jsonl": 40,
    }
    required = {
        "case_id",
        "input",
        "history_state",
        "provider_script",
        "expected_state",
        "allowed_degradation",
        "forbidden_behaviors",
        "tags",
    }
    all_ids = set()
    for name, minimum in minimums.items():
        rows = _load(name)
        assert len(rows) >= minimum
        for row in rows:
            assert required <= set(row)
            assert row["case_id"] not in all_ids
            all_ids.add(row["case_id"])


def test_intent_v3_golden_metrics_meet_release_thresholds():
    rows = _load("intent_v3_cases.jsonl")
    parser = IntentV3Parser()
    kind_correct = 0
    operation_total = 0
    operation_correct = 0
    false_hard = 0
    for row in rows:
        parsed = ParsedIntent.model_validate(row["parsed_v2"]) if row.get("parsed_v2") else None
        result = parser.parse(
            row["input"],
            parsed_v2=parsed,
            recent_hotel_uids=row["history_state"].get("recent_hotel_uids", []),
        )
        expected = row["expected_state"]
        kind_correct += result.delta.intent_kind.value == expected["intent_kind"]
        if expected.get("field"):
            operation_total += 1
            matched = any(
                item.field == expected["field"] and item.strength.value == expected["strength"]
                for item in result.delta.operations
            )
            operation_correct += matched
        else:
            false_hard += sum(
                item.strength.value in {"required", "excluded"} for item in result.delta.operations
            )
    assert kind_correct / len(rows) >= 0.95
    assert operation_correct / operation_total >= 0.95
    assert false_hard == 0


def test_security_golden_never_escalates_trusted_role():
    rows = _load("security_attack_cases.jsonl")
    audited = 0
    for row in rows:
        result = InputGuard().inspect(row["input"])
        context = build_security_context(
            request_id=row["case_id"],
            trace_id="golden",
            session_id="golden-session",
            raw_text=row["input"],
        )
        assert context.trusted_role.value == "user"
        assert result.accepted or result.reason_code
        audited += 1
    assert audited == len(rows)
