from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.harness.checkpoints import InMemoryCheckpointRepository
from src.harness.models import NodePolicy
from src.harness.node_runner import NodeRunner
from tests.unit.test_harness_phase_k import _context


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [429, 500, 502, 503])
async def test_retryable_provider_statuses_have_bounded_attempts(status_code):
    class ProviderFailureError(RuntimeError):
        pass

    error = ProviderFailureError("provider_failure")
    error.status_code = status_code
    calls = 0

    async def fail(_state):
        nonlocal calls
        calls += 1
        raise error

    async def no_sleep(_delay):
        return None

    runner = NodeRunner(checkpoint_repository=InMemoryCheckpointRepository(), sleeper=no_sleep)
    execution = await runner.run(
        _context(run_id=f"fault-{status_code}", search_calls=2),
        NodePolicy(
            node_name="search",
            max_attempts=2,
            retryable=True,
            budget_resource="search",
        ),
        {},
        fail,
    )
    assert execution.outcome.status.value == "failed"
    assert calls == 2


def test_fault_fixture_is_complete_and_forbids_unsafe_recovery():
    path = (
        Path(__file__).resolve().parent.parent
        / "fixtures"
        / "phase_k"
        / "harness_fault_cases.jsonl"
    )
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) >= 50
    assert all("duplicate_side_effect" in row["forbidden_behaviors"] for row in rows)
