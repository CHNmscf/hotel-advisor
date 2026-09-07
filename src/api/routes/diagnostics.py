"""Diagnostics API for local observability panels."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query

from src.core.observability import (
    latest_query_trace,
    read_events,
    summarize_events,
    test_report_path,
)
from src.security.diagnostics_auth import require_diagnostics_access

router = APIRouter(dependencies=[Depends(require_diagnostics_access)])


@router.get("/diagnostics/summary")
async def diagnostics_summary(limit: int = Query(default=500, ge=1, le=5000)) -> dict:
    events = read_events(limit=limit)
    return summarize_events(events)


@router.get("/diagnostics/latest")
async def diagnostics_latest() -> dict:
    trace = latest_query_trace()
    if not trace:
        return {"query_id": None, "trace_id": None, "events": []}
    return trace


@router.get("/diagnostics/queries/{query_id}")
async def diagnostics_query(query_id: str, limit: int = Query(default=500, ge=1, le=5000)) -> dict:
    events = read_events(limit=limit, query_id=query_id)
    trace_id = events[-1].get("trace_id") if events else None
    return {"query_id": query_id, "trace_id": trace_id, "events": events}


@router.get("/diagnostics/events")
async def diagnostics_events(
    limit: int = Query(default=200, ge=1, le=5000),
    query_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    return {
        "events": read_events(limit=limit, query_id=query_id, trace_id=trace_id),
        "limit": limit,
    }


@router.get("/diagnostics/tests/latest")
async def diagnostics_tests_latest() -> dict:
    path = test_report_path() / "latest.json"
    if not path.exists():
        return {"status": "empty", "tests": [], "summary": {"passed": 0, "failed": 0}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {
            "status": "error",
            "message": "diagnostics_report_unavailable",
            "tests": [],
            "summary": {"passed": 0, "failed": 0},
        }
