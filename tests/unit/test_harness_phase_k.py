from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.harness.budgets import BudgetExceededError, BudgetTracker
from src.harness.checkpoints import (
    CheckpointVersionError,
    InMemoryCheckpointRepository,
    SQLiteCheckpointRepository,
)
from src.harness.circuit_breaker import CircuitBreaker
from src.harness.deadlines import Deadline
from src.harness.idempotency import idempotency_key
from src.harness.models import AgentRunContext, CheckpointRecord, ExecutionBudget, NodePolicy
from src.harness.node_runner import NodeRunner
from src.harness.release_gate import ReleaseGate
from src.harness.replay import policy_digest


def _context(run_id="run-1", **budget_updates):
    budget = ExecutionBudget(**budget_updates)
    now = datetime.now(UTC)
    return AgentRunContext(
        run_id=run_id,
        request_id="request-1",
        trace_id="trace-1",
        session_id_hash="hash",
        started_at=now,
        deadline_at=now + timedelta(seconds=5),
        mode="test",
        budget=budget,
    )


def test_budget_is_atomic_and_never_overshoots():
    tracker = BudgetTracker(ExecutionBudget(search_calls=2))
    assert tracker.consume("search") == 1
    assert tracker.consume("search") == 0
    with pytest.raises(BudgetExceededError):
        tracker.consume("search")
    assert tracker.snapshot()["search_calls"] == 0


def test_cost_budget_never_overshoots():
    tracker = BudgetTracker(ExecutionBudget(estimated_cost_limit=0.1))
    assert tracker.consume_cost(0.06) == pytest.approx(0.06)
    with pytest.raises(BudgetExceededError):
        tracker.consume_cost(0.05)


def test_child_deadline_is_bounded_by_total_deadline():
    ticks = iter([10.0, 10.5])
    deadline = Deadline(1000, clock=lambda: next(ticks))
    assert deadline.child_timeout_seconds(5000) == pytest.approx(0.5)


def test_circuit_breaker_open_and_half_open_with_fake_clock():
    now = [0.0]
    breaker = CircuitBreaker(failure_threshold=2, recovery_seconds=10, clock=lambda: now[0])
    breaker.failure("search")
    assert breaker.allow("search") is True
    breaker.failure("search")
    assert breaker.allow("search") is False
    now[0] = 11
    assert breaker.allow("search") is True
    assert breaker.state("search") == "half_open"
    breaker.success("search")
    assert breaker.state("search") == "closed"


def test_idempotency_key_is_stable_and_versioned():
    first = idempotency_key("r1", "decision", "v1")
    assert first == idempotency_key("r1", "decision", "v1")
    assert first != idempotency_key("r1", "decision", "v2")


@pytest.mark.asyncio
async def test_retryable_429_succeeds_once_without_duplicate_result():
    class RateLimitedError(RuntimeError):
        status_code = 429

    calls = []

    async def operation(_state):
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            raise RateLimitedError("retry")
        return {"value": "ok"}

    async def no_sleep(_delay):
        return None

    runner = NodeRunner(
        checkpoint_repository=InMemoryCheckpointRepository(),
        sleeper=no_sleep,
    )
    execution = await runner.run(
        _context(text_model_calls=2),
        NodePolicy(
            node_name="intent_llm",
            max_attempts=2,
            retryable=True,
            budget_resource="text_model",
        ),
        {"raw_text": "南昌"},
        operation,
    )
    assert execution.output == {"value": "ok"}
    assert execution.outcome.attempts == 2
    assert calls == [1, 2]


@pytest.mark.asyncio
async def test_schema_failure_is_not_retried():
    calls = 0

    async def invalid(_state):
        nonlocal calls
        calls += 1
        raise ValueError("schema_invalid")

    runner = NodeRunner(checkpoint_repository=InMemoryCheckpointRepository())
    execution = await runner.run(
        _context(run_id="schema-run"),
        NodePolicy(node_name="intent", max_attempts=3, retryable=True),
        {},
        invalid,
    )
    assert execution.outcome.status.value == "failed"
    assert calls == 1


@pytest.mark.asyncio
async def test_expired_total_deadline_never_invokes_node():
    calls = 0

    async def operation(_state):
        nonlocal calls
        calls += 1
        return {"unexpected": True}

    context = _context(run_id="expired-run").model_copy(
        update={"deadline_at": datetime.now(UTC) - timedelta(milliseconds=1)}
    )
    runner = NodeRunner(checkpoint_repository=InMemoryCheckpointRepository())
    execution = await runner.run(
        context,
        NodePolicy(node_name="expired_node"),
        {},
        operation,
    )

    assert execution.output == {}
    assert execution.outcome.status.value == "timed_out"
    assert execution.outcome.error_code == "total_deadline_exceeded"
    assert calls == 0


@pytest.mark.asyncio
async def test_checkpoint_resume_does_not_reexecute_successful_node():
    repository = InMemoryCheckpointRepository()
    runner = NodeRunner(checkpoint_repository=repository)
    calls = 0

    async def operation(_state):
        nonlocal calls
        calls += 1
        return {"value": 42}

    context = _context(run_id="resume-run")
    policy = NodePolicy(node_name="pure_node", reuse_checkpoint=True)
    first = await runner.run(context, policy, {}, operation)
    second = await runner.run(context, policy, {}, operation)
    assert first.output == second.output == {"value": 42}
    assert calls == 1
    assert second.outcome.fallback_action == "checkpoint_reuse"


def test_sqlite_checkpoint_detects_corruption(tmp_path):
    repository = SQLiteCheckpointRepository(tmp_path / "checkpoints.sqlite3")
    record = CheckpointRecord(
        checkpoint_id="cp1",
        run_id="run1",
        node_name="node1",
        stage="after",
        successful=True,
        output={"ok": True},
    )
    repository.save(record)
    with repository._connect() as connection:
        connection.execute(
            "UPDATE phase_k_checkpoints SET schema_version='old' WHERE checkpoint_id='cp1'"
        )
    with pytest.raises(CheckpointVersionError):
        repository.latest_success("run1", "node1")


def test_policy_digest_ignores_volatile_ids_but_not_policy_result():
    first = {"decision_id": "a", "status": "eligible", "policy_version": "v1"}
    second = {"decision_id": "b", "status": "eligible", "policy_version": "v1"}
    changed = {"decision_id": "c", "status": "ineligible", "policy_version": "v1"}
    assert policy_digest(first) == policy_digest(second)
    assert policy_digest(first) != policy_digest(changed)


def test_release_gate_blocks_missing_live_contract_and_zero_tolerance_failure():
    metrics = {
        "hard_constraint_violation_rate": 0,
        "critical_intent_slot_accuracy": 0.96,
        "intent_slot_f1": 0.92,
        "decision_traceability_coverage": 1,
        "replay_policy_consistency": 1,
        "safe_degradation_rate": 1,
        "checkpoint_resume_success_rate": 1,
    }
    missing = ReleaseGate().evaluate(metrics, live_contract_status="not_run_missing_credentials")
    assert missing["can_enforce"] is False
    metrics["hard_constraint_violation_rate"] = 0.01
    failed = ReleaseGate().evaluate(metrics, live_contract_status="passed")
    assert "hard_constraint_violation_rate" in failed["failures"]
