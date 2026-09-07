from __future__ import annotations

import pytest

from src.intent_v3.models import (
    EffectiveIntentV3,
    IntentDelta,
    IntentOperation,
    IntentOperationType,
    IntentSource,
    RequirementStrength,
)


def test_unset_requires_null_value():
    with pytest.raises(ValueError):
        IntentOperation(op="unset", field="budget_max", value=300)


def test_remove_only_supports_collection_field():
    with pytest.raises(ValueError):
        IntentOperation(op="remove", field="location", value="南昌")


def test_profile_cannot_create_hard_constraint():
    with pytest.raises(ValueError):
        IntentOperation(
            op="add",
            field="brand",
            value="atour",
            strength="required",
            source="explicit_user_profile",
        )


def test_non_explicit_current_input_cannot_create_hard_constraint():
    with pytest.raises(ValueError):
        IntentOperation(
            op="add",
            field="facility",
            value="elevator",
            strength="required",
            source="current_user_input",
            explicit=False,
        )


def test_effective_intent_rejects_unknown_slots():
    with pytest.raises(ValueError):
        EffectiveIntentV3(slot_values={"arbitrary_tool": "delete_all"})


def test_delta_requires_clarify_reason():
    with pytest.raises(ValueError):
        IntentDelta(needs_clarification=True)


def test_valid_hard_operation_contract():
    operation = IntentOperation(
        op=IntentOperationType.ADD,
        field="facility",
        value="elevator",
        strength=RequirementStrength.REQUIRED,
        source=IntentSource.CURRENT_USER_INPUT,
        evidence_span="必须有电梯",
    )
    assert operation.semantic_key()[0] == "facility"
