"""Fail-closed production protection for diagnostics and metrics."""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException

from src.core.observability import record_event
from src.core.settings import get_settings


async def require_diagnostics_access(
    x_diagnostics_token: str | None = Header(default=None, alias="X-Diagnostics-Token"),
) -> None:
    cfg = get_settings().security
    if cfg.environment in {"development", "test"} and not cfg.diagnostics_admin_token:
        return
    if cfg.diagnostics_public and cfg.environment != "production":
        return
    configured = cfg.diagnostics_admin_token
    if configured and x_diagnostics_token and hmac.compare_digest(configured, x_diagnostics_token):
        return
    record_event(
        component="security",
        operation="security.diagnostics_access_denied",
        status="blocked",
        summary="Diagnostics authentication failed",
        metrics={"environment": cfg.environment, "token_configured": bool(configured)},
    )
    raise HTTPException(status_code=403, detail="diagnostics_access_denied")
