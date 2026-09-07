"""Lightweight observability for local diagnostics.

The module is intentionally dependency-free: events are appended as JSONL and
all failures are swallowed so diagnostics never block the product flow.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import math
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.core.settings import PROJECT_ROOT, get_settings

_TRACE_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)
_QUERY_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("query_id", default=None)

SENSITIVE_KEYS = {
    "api_key",
    "authorization",
    "password",
    "prompt",
    "messages",
    "raw_response",
    "user_input",
    "query",
    "cookie",
    "database_url",
    "connection_string",
    "session_token",
}


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def current_trace_id() -> str | None:
    return _TRACE_ID.get()


def current_query_id() -> str | None:
    return _QUERY_ID.get()


def hash_identifier(value: str | None) -> str | None:
    if not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def text_digest(value: str | None) -> dict[str, Any]:
    if value is None:
        return {"length": 0, "sha256": None}
    return {
        "length": len(value),
        "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest()[:16],
    }


def estimate_tokens(value: str | list[dict[str, Any]] | None) -> int:
    if value is None:
        return 0
    if isinstance(value, list):
        text = " ".join(str(item.get("content", "")) for item in value)
    else:
        text = str(value)
    # A stable local estimate; avoids provider-specific tokenizers in diagnostics.
    return max(1, math.ceil(len(text) / 4)) if text else 0


def estimate_cost(tokens: int, *, per_1k: float = 0.002) -> float:
    return round((tokens / 1000.0) * per_1k, 6)


def event_store_path() -> Path:
    try:
        configured = get_settings().observability.event_store_path
    except Exception:
        configured = "./data/diagnostics/events.jsonl"
    path = Path(configured)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def test_report_path() -> Path:
    try:
        configured = get_settings().observability.test_report_path
    except Exception:
        configured = "./reports/diagnostics"
    path = Path(configured)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def _enabled() -> bool:
    try:
        return bool(get_settings().observability.enabled)
    except Exception:
        return True


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text.lower() in SENSITIVE_KEYS:
                sanitized[key_text] = text_digest(str(item) if item is not None else None)
            else:
                sanitized[key_text] = _sanitize(item)
        return sanitized
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def set_trace_context(trace_id: str | None = None, query_id: str | None = None) -> tuple[Any, Any]:
    trace_token = _TRACE_ID.set(trace_id or new_trace_id())
    query_token = _QUERY_ID.set(query_id)
    return trace_token, query_token


def reset_trace_context(tokens: tuple[Any, Any]) -> None:
    trace_token, query_token = tokens
    _TRACE_ID.reset(trace_token)
    _QUERY_ID.reset(query_token)


@contextlib.contextmanager
def use_trace(trace_id: str | None = None, query_id: str | None = None) -> Iterator[str]:
    tokens = set_trace_context(trace_id=trace_id, query_id=query_id)
    try:
        active = current_trace_id() or new_trace_id()
        yield active
    finally:
        reset_trace_context(tokens)


def record_event(
    *,
    component: str,
    operation: str,
    status: str = "ok",
    duration_ms: float | None = None,
    summary: str = "",
    error_type: str | None = None,
    error_message: str | None = None,
    fallback_reason: str | None = None,
    metrics: dict[str, Any] | None = None,
    trace_id: str | None = None,
    query_id: str | None = None,
) -> dict[str, Any]:
    event = {
        "event_id": uuid.uuid4().hex[:16],
        "trace_id": trace_id or current_trace_id(),
        "query_id": query_id or current_query_id(),
        "timestamp": utc_now_iso(),
        "component": component,
        "operation": operation,
        "status": status,
        "duration_ms": round(float(duration_ms), 2) if duration_ms is not None else None,
        "summary": summary,
        "error_type": error_type,
        "error_message": str(error_message)[:300] if error_message else None,
        "fallback_reason": fallback_reason,
        "metrics": _sanitize(metrics or {}),
    }

    if not _enabled():
        return event

    try:
        path = event_store_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
    except Exception:
        pass
    return event


@contextlib.contextmanager
def observed_span(
    component: str,
    operation: str,
    *,
    summary: str = "",
    metrics: dict[str, Any] | None = None,
    fallback_reason: str | None = None,
) -> Iterator[dict[str, Any]]:
    start = time.perf_counter()
    span_metrics = metrics.copy() if metrics else {}
    try:
        yield span_metrics
    except Exception as exc:
        record_event(
            component=component,
            operation=operation,
            status="error",
            duration_ms=(time.perf_counter() - start) * 1000,
            summary=summary,
            error_type=exc.__class__.__name__,
            error_message=str(exc),
            fallback_reason=fallback_reason,
            metrics=span_metrics,
        )
        raise
    else:
        status = str(span_metrics.pop("status", "ok"))
        record_event(
            component=component,
            operation=operation,
            status=status,
            duration_ms=(time.perf_counter() - start) * 1000,
            summary=summary,
            fallback_reason=span_metrics.pop("fallback_reason", fallback_reason),
            metrics=span_metrics,
        )


def read_events(
    *,
    limit: int = 200,
    query_id: str | None = None,
    trace_id: str | None = None,
) -> list[dict[str, Any]]:
    path = event_store_path()
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if query_id and event.get("query_id") != query_id:
                continue
            if trace_id and event.get("trace_id") != trace_id:
                continue
            events.append(event)
            if len(events) >= limit:
                break
    except Exception:
        return []
    return list(reversed(events))


def summarize_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    if not events:
        return {
            "request_count": 0,
            "success_rate": 0,
            "error_rate": 0,
            "avg_duration_ms": 0,
            "p95_duration_ms": 0,
            "estimated_cost": 0,
            "rag_hit_rate": 0,
            "recent_errors": [],
        }

    durations = sorted(
        float(event["duration_ms"])
        for event in events
        if isinstance(event.get("duration_ms"), (int, float))
    )
    errors = [event for event in events if event.get("status") == "error"]
    rag_events = [event for event in events if event.get("component") == "rag"]
    rag_hits = [
        event
        for event in rag_events
        if float(event.get("metrics", {}).get("hit_count", 0) or 0) > 0
    ]
    cost = sum(float(event.get("metrics", {}).get("cost_estimate", 0) or 0) for event in events)
    p95_idx = max(0, math.ceil(len(durations) * 0.95) - 1) if durations else 0
    return {
        "request_count": len(events),
        "success_rate": round((len(events) - len(errors)) / len(events), 4),
        "error_rate": round(len(errors) / len(events), 4),
        "avg_duration_ms": round(sum(durations) / len(durations), 2) if durations else 0,
        "p95_duration_ms": round(durations[p95_idx], 2) if durations else 0,
        "estimated_cost": round(cost, 6),
        "rag_hit_rate": round(len(rag_hits) / len(rag_events), 4) if rag_events else 0,
        "recent_errors": errors[-5:],
    }


def latest_query_trace() -> dict[str, Any] | None:
    events = read_events(limit=500)
    for event in reversed(events):
        query_id = event.get("query_id")
        if query_id:
            query_events = read_events(limit=500, query_id=query_id)
            return {"query_id": query_id, "trace_id": event.get("trace_id"), "events": query_events}
    return None


def prometheus_metrics() -> str:
    events = read_events(limit=1000)
    summary = summarize_events(events)
    lines = [
        "# HELP hotel_advisor_observability_events_total Total diagnostic events.",
        "# TYPE hotel_advisor_observability_events_total counter",
        f"hotel_advisor_observability_events_total {summary['request_count']}",
        "# HELP hotel_advisor_observability_error_rate Recent diagnostic error rate.",
        "# TYPE hotel_advisor_observability_error_rate gauge",
        f"hotel_advisor_observability_error_rate {summary['error_rate']}",
        "# HELP hotel_advisor_observability_p95_duration_ms Recent P95 event duration.",
        "# TYPE hotel_advisor_observability_p95_duration_ms gauge",
        f"hotel_advisor_observability_p95_duration_ms {summary['p95_duration_ms']}",
        "# HELP hotel_advisor_observability_estimated_cost Recent estimated cost.",
        "# TYPE hotel_advisor_observability_estimated_cost gauge",
        f"hotel_advisor_observability_estimated_cost {summary['estimated_cost']}",
        "# HELP hotel_advisor_rag_hit_rate Recent RAG hit rate.",
        "# TYPE hotel_advisor_rag_hit_rate gauge",
        f"hotel_advisor_rag_hit_rate {summary['rag_hit_rate']}",
    ]
    return "\n".join(lines) + "\n"
