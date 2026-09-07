"""Unified node timeout, budget, retry, circuit, checkpoint and outcome runner."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.encoders import jsonable_encoder

from src.core.observability import record_event
from src.core.settings import PROJECT_ROOT, get_settings
from src.harness.budgets import BudgetExceededError, budget_registry
from src.harness.checkpoints import InMemoryCheckpointRepository, SQLiteCheckpointRepository
from src.harness.circuit_breaker import CircuitBreaker, circuit_breaker
from src.harness.deadlines import Deadline
from src.harness.models import (
    AgentRunContext,
    CheckpointRecord,
    ExecutionBudget,
    NodeOutcome,
    NodePolicy,
    NodeStatus,
    RunMode,
)
from src.harness.retry_policy import backoff_seconds, is_retryable
from src.harness.serialization import rehydrate_node_output
from src.security.redaction import redact

NodeCallable = Callable[[dict[str, Any]], Awaitable[dict[str, Any]] | dict[str, Any]]


def _digest(value: Any) -> str:
    encoded = json.dumps(jsonable_encoder(value), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def create_run_context(
    *,
    request_id: str,
    trace_id: str,
    session_id: str,
    security_context_ref: str = "",
    mode: str | None = None,
) -> AgentRunContext:
    settings = get_settings()
    budget = ExecutionBudget(
        total_deadline_ms=settings.harness.total_deadline_ms,
        text_model_calls=settings.harness.text_model_calls,
        embedding_calls=settings.harness.embedding_calls,
        search_calls=settings.harness.search_calls,
        online_vision_calls=settings.harness.online_vision_calls,
        max_input_tokens=settings.harness.max_input_tokens,
        max_output_tokens=settings.harness.max_output_tokens,
        estimated_cost_limit=settings.harness.estimated_cost_limit,
        max_node_attempts=settings.harness.max_node_attempts,
    )
    started = datetime.now(UTC)
    selected_mode = mode or (settings.phase_k.mode if settings.phase_k.enabled else "test")
    return AgentRunContext(
        run_id=uuid.uuid4().hex,
        request_id=request_id,
        trace_id=trace_id,
        query_id=request_id,
        session_id_hash=hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16],
        started_at=started,
        deadline_at=started + timedelta(milliseconds=budget.total_deadline_ms),
        mode=RunMode(selected_mode),
        config_version=settings.phase_k.config_version,
        graph_version=settings.phase_k.graph_version,
        model_versions={"text": settings.llm.text_model, "vision": settings.llm.vision_model},
        prompt_versions={"intent": "intent_v3_1", "visual": "visual_v2.0"},
        policy_versions={"constraints": settings.constraints.policy_version},
        budget=budget,
        security_context_ref=security_context_ref,
    )


@dataclass
class NodeExecution:
    output: dict[str, Any]
    outcome: NodeOutcome


class NodeRunner:
    def __init__(
        self,
        *,
        checkpoint_repository=None,
        breaker: CircuitBreaker | None = None,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.breaker = breaker or circuit_breaker
        self.sleeper = sleeper
        if checkpoint_repository is not None:
            self.checkpoints = checkpoint_repository
        else:
            cfg = get_settings().harness
            if cfg.checkpoint_enabled:
                path = Path(cfg.checkpoint_path)
                if not path.is_absolute():
                    path = PROJECT_ROOT / path
                self.checkpoints = SQLiteCheckpointRepository(path)
            else:
                self.checkpoints = InMemoryCheckpointRepository()

    async def run(
        self,
        context: AgentRunContext,
        policy: NodePolicy,
        state: dict[str, Any],
        call: NodeCallable,
    ) -> NodeExecution:
        start = time.perf_counter()
        node_run_id = uuid.uuid4().hex
        input_digest = _digest(redact(jsonable_encoder(state)))
        tracker = budget_registry.get_or_create(context.run_id, context.budget)

        if policy.reuse_checkpoint:
            cached = self.checkpoints.latest_success(context.run_id, policy.node_name)
            if cached is not None:
                outcome = NodeOutcome(
                    run_id=context.run_id,
                    node_run_id=node_run_id,
                    node=policy.node_name,
                    attempts=0,
                    status=NodeStatus.SUCCESS,
                    duration_ms=(time.perf_counter() - start) * 1000,
                    input_digest=input_digest,
                    output_digest=cached.output_digest,
                    checkpoint_id=cached.checkpoint_id,
                    fallback_used=True,
                    fallback_action="checkpoint_reuse",
                )
                return NodeExecution(
                    output=rehydrate_node_output(policy.node_name, cached.output),
                    outcome=outcome,
                )

        if policy.circuit_breaker_key and not self.breaker.allow(policy.circuit_breaker_key):
            return self._failure(
                context,
                policy,
                node_run_id,
                input_digest,
                NodeStatus.CIRCUIT_OPEN,
                "circuit_open",
                start,
            )

        total_remaining_ms = max(
            0, int((context.deadline_at - datetime.now(UTC)).total_seconds() * 1000)
        )
        if total_remaining_ms <= 0:
            return self._failure(
                context,
                policy,
                node_run_id,
                input_digest,
                NodeStatus.TIMED_OUT,
                "total_deadline_exceeded",
                start,
            )
        deadline = Deadline(total_remaining_ms)
        attempts = min(policy.max_attempts, context.budget.max_node_attempts)
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                if policy.budget_resource:
                    tracker.consume(policy.budget_resource)
                timeout = deadline.child_timeout_seconds(policy.timeout_ms)
                value = call(state)
                output = (
                    await asyncio.wait_for(value, timeout=timeout)
                    if inspect.isawaitable(value)
                    else value
                )
                if not isinstance(output, dict):
                    raise TypeError("node_output_must_be_dict")
                if policy.circuit_breaker_key:
                    self.breaker.success(policy.circuit_breaker_key)
                checkpoint_id = None
                output_digest = _digest(output)
                if policy.checkpoint_after:
                    record = CheckpointRecord(
                        checkpoint_id=uuid.uuid4().hex,
                        run_id=context.run_id,
                        node_name=policy.node_name,
                        stage="after",
                        state=redact(jsonable_encoder(state)),
                        output=redact(jsonable_encoder(output)),
                        output_digest=output_digest,
                        successful=True,
                    )
                    self.checkpoints.save(record)
                    checkpoint_id = record.checkpoint_id
                outcome = NodeOutcome(
                    run_id=context.run_id,
                    node_run_id=node_run_id,
                    node=policy.node_name,
                    attempts=attempt,
                    status=NodeStatus.SUCCESS,
                    duration_ms=(time.perf_counter() - start) * 1000,
                    input_digest=input_digest,
                    output_digest=output_digest,
                    checkpoint_id=checkpoint_id,
                )
                self._record(outcome, tracker.snapshot())
                return NodeExecution(output=output, outcome=outcome)
            except BudgetExceededError as exc:
                return self._failure(
                    context,
                    policy,
                    node_run_id,
                    input_digest,
                    NodeStatus.BUDGET_EXHAUSTED,
                    str(exc),
                    start,
                    attempts=attempt - 1,
                )
            except (Exception, asyncio.CancelledError) as exc:
                if isinstance(exc, asyncio.CancelledError):
                    raise
                last_error = exc
                retry = (
                    policy.retryable
                    and policy.idempotent
                    and is_retryable(exc)
                    and attempt < attempts
                )
                if not retry:
                    if policy.circuit_breaker_key and is_retryable(exc):
                        self.breaker.failure(policy.circuit_breaker_key)
                    status = (
                        NodeStatus.TIMED_OUT
                        if isinstance(exc, (TimeoutError, asyncio.TimeoutError))
                        else NodeStatus.FAILED
                    )
                    return self._failure(
                        context,
                        policy,
                        node_run_id,
                        input_digest,
                        status,
                        exc.__class__.__name__,
                        start,
                        attempts=attempt,
                    )
                await self.sleeper(backoff_seconds(attempt))
        raise AssertionError(f"unreachable node retry state: {last_error}")

    def _failure(
        self,
        context: AgentRunContext,
        policy: NodePolicy,
        node_run_id: str,
        input_digest: str,
        status: NodeStatus,
        error_code: str,
        start: float,
        *,
        attempts: int = 0,
    ) -> NodeExecution:
        outcome = NodeOutcome(
            run_id=context.run_id,
            node_run_id=node_run_id,
            node=policy.node_name,
            attempts=attempts,
            status=status,
            error_code=error_code,
            duration_ms=(time.perf_counter() - start) * 1000,
            fallback_used=policy.fallback_action != "fail_closed",
            fallback_action=policy.fallback_action,
            input_digest=input_digest,
        )
        self._record(outcome, {})
        return NodeExecution(output={}, outcome=outcome)

    @staticmethod
    def _record(outcome: NodeOutcome, budget: dict) -> None:
        record_event(
            component="harness",
            operation="harness.node_outcome",
            status=outcome.status.value,
            duration_ms=outcome.duration_ms,
            summary="Controlled graph node execution",
            metrics={
                "run_id": outcome.run_id,
                "node_run_id": outcome.node_run_id,
                "node": outcome.node,
                "attempts": outcome.attempts,
                "error_code": outcome.error_code,
                "checkpoint_id": outcome.checkpoint_id,
                "budget": budget,
            },
        )
