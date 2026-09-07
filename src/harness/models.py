"""Typed run, budget, node and checkpoint contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class RunMode(StrEnum):
    TEST = "test"
    SHADOW = "shadow"
    ENFORCE = "enforce"
    REPLAY = "replay"


class NodeStatus(StrEnum):
    SUCCESS = "success"
    DEGRADED = "degraded"
    FAILED = "failed"
    BLOCKED = "blocked"
    TIMED_OUT = "timed_out"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CIRCUIT_OPEN = "circuit_open"


class ExecutionBudget(BaseModel):
    total_deadline_ms: int = Field(default=15000, ge=1)
    text_model_calls: int = Field(default=2, ge=0)
    embedding_calls: int = Field(default=2, ge=0)
    search_calls: int = Field(default=3, ge=0)
    online_vision_calls: int = Field(default=0, ge=0)
    max_input_tokens: int = Field(default=6000, ge=0)
    max_output_tokens: int = Field(default=6000, ge=0)
    estimated_cost_limit: float = Field(default=0.2, ge=0)
    max_node_attempts: int = Field(default=3, ge=1)


class AgentRunContext(BaseModel):
    run_id: str
    request_id: str
    trace_id: str
    query_id: str | None = None
    session_id_hash: str
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    deadline_at: datetime
    mode: RunMode = RunMode.SHADOW
    config_version: str = "phase_k_v1"
    graph_version: str = "recommendation_graph_k1"
    model_versions: dict[str, str] = Field(default_factory=dict)
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    policy_versions: dict[str, str] = Field(default_factory=dict)
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)
    security_context_ref: str = ""


class NodePolicy(BaseModel):
    node_name: str
    timeout_ms: int = Field(default=3000, ge=1)
    max_attempts: int = Field(default=1, ge=1, le=10)
    retryable: bool = False
    idempotent: bool = True
    circuit_breaker_key: str | None = None
    concurrency_key: str | None = None
    budget_resource: str | None = None
    fallback_action: str = "fail_closed"
    checkpoint_before: bool = False
    checkpoint_after: bool = True
    reuse_checkpoint: bool = True
    criticality: str = "critical"


class NodeOutcome(BaseModel):
    run_id: str
    node_run_id: str
    node: str
    attempts: int = Field(default=0, ge=0)
    status: NodeStatus
    error_code: str | None = None
    duration_ms: float = Field(default=0, ge=0)
    fallback_used: bool = False
    fallback_action: str | None = None
    input_digest: str = ""
    output_digest: str = ""
    checkpoint_id: str | None = None
    cost: float = Field(default=0, ge=0)


class CheckpointRecord(BaseModel):
    checkpoint_id: str
    run_id: str
    node_name: str
    stage: str
    schema_version: str = "phase_k_checkpoint_v1"
    state: dict = Field(default_factory=dict)
    output: dict = Field(default_factory=dict)
    output_digest: str = ""
    successful: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
