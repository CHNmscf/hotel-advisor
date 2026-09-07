from __future__ import annotations

import json

from fastapi.testclient import TestClient

from src.api.routes import diagnostics
from src.api.app import app
from src.core import observability as obs


def test_diagnostics_summary_and_query_trace(tmp_path, monkeypatch):
    events_path = tmp_path / "events.jsonl"
    monkeypatch.setattr(obs, "event_store_path", lambda: events_path)

    obs.record_event(
        component="api",
        operation="search.completed",
        query_id="query-1",
        trace_id="trace-1",
        duration_ms=25,
        metrics={"candidate_count": 2},
    )

    client = TestClient(app)
    summary = client.get("/api/diagnostics/summary").json()
    trace = client.get("/api/diagnostics/queries/query-1").json()
    events = client.get("/api/diagnostics/events").json()

    assert summary["request_count"] == 1
    assert trace["query_id"] == "query-1"
    assert trace["events"][0]["operation"] == "search.completed"
    assert events["events"][0]["trace_id"] == "trace-1"


def test_diagnostics_tests_latest_reads_report(tmp_path, monkeypatch):
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    (report_dir / "latest.json").write_text(
        json.dumps({"status": "passed", "tests": [], "summary": {"passed": 1, "failed": 0}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(diagnostics, "test_report_path", lambda: report_dir)

    client = TestClient(app)
    data = client.get("/api/diagnostics/tests/latest").json()

    assert data["status"] == "passed"
    assert data["summary"]["passed"] == 1


def test_metrics_endpoint_returns_prometheus_text(tmp_path, monkeypatch):
    events_path = tmp_path / "events.jsonl"
    monkeypatch.setattr(obs, "event_store_path", lambda: events_path)
    obs.record_event(component="api", operation="test", duration_ms=5, metrics={})

    client = TestClient(app)
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "hotel_advisor_observability_events_total" in response.text
