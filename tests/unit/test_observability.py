from __future__ import annotations

import json

from src.core import observability as obs


def test_record_event_sanitizes_sensitive_metrics(tmp_path, monkeypatch):
    events_path = tmp_path / "events.jsonl"
    monkeypatch.setattr(obs, "event_store_path", lambda: events_path)

    with obs.use_trace(trace_id="trace-1", query_id="query-1"):
        event = obs.record_event(
            component="llm",
            operation="chat",
            metrics={"prompt": "secret prompt", "model": "qwen3-max"},
        )

    assert event["trace_id"] == "trace-1"
    assert event["query_id"] == "query-1"
    written = json.loads(events_path.read_text(encoding="utf-8").splitlines()[0])
    assert written["metrics"]["model"] == "qwen3-max"
    assert written["metrics"]["prompt"]["length"] == len("secret prompt")
    assert "secret prompt" not in events_path.read_text(encoding="utf-8")


def test_summarize_events_reports_error_rate_and_rag_hit_rate():
    events = [
        {
            "component": "api",
            "status": "ok",
            "duration_ms": 10,
            "metrics": {"cost_estimate": 0.1},
        },
        {
            "component": "rag",
            "status": "ok",
            "duration_ms": 20,
            "metrics": {"hit_count": 3},
        },
        {
            "component": "rag",
            "status": "error",
            "duration_ms": 30,
            "metrics": {"hit_count": 0},
        },
    ]

    summary = obs.summarize_events(events)

    assert summary["request_count"] == 3
    assert summary["error_rate"] == 0.3333
    assert summary["rag_hit_rate"] == 0.5
    assert summary["estimated_cost"] == 0.1


def test_prometheus_metrics_contains_expected_names(tmp_path, monkeypatch):
    events_path = tmp_path / "events.jsonl"
    monkeypatch.setattr(obs, "event_store_path", lambda: events_path)
    obs.record_event(component="api", operation="test", duration_ms=12, metrics={})

    output = obs.prometheus_metrics()

    assert "hotel_advisor_observability_events_total" in output
    assert "hotel_advisor_observability_p95_duration_ms" in output
