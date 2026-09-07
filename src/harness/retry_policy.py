"""Retry classification. Business/security/schema failures never retry."""

from __future__ import annotations

import asyncio
import random

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def is_retryable(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError)):
        return True
    status = getattr(exc, "status_code", None)
    return status in _RETRYABLE_STATUS


def backoff_seconds(attempt: int, *, base: float = 0.05, jitter: float = 0.2) -> float:
    delay = base * (2 ** max(0, attempt - 1))
    return delay * (1 + random.uniform(-jitter, jitter))
