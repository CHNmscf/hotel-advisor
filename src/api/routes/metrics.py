"""Prometheus-compatible metrics endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse

from src.core.observability import prometheus_metrics
from src.security.diagnostics_auth import require_diagnostics_access

router = APIRouter(dependencies=[Depends(require_diagnostics_access)])


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics() -> str:
    return prometheus_metrics()
