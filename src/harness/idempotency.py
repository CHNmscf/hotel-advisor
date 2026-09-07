"""Stable semantic idempotency keys and a local result registry."""

from __future__ import annotations

import hashlib
import threading
from typing import Any


def idempotency_key(request_id: str, operation: str, semantic_version: str) -> str:
    raw = f"{request_id}:{operation}:{semantic_version}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class IdempotencyRegistry:
    def __init__(self) -> None:
        self._items: dict[str, Any] = {}
        self._lock = threading.RLock()

    def get(self, key: str) -> Any:
        with self._lock:
            return self._items.get(key)

    def put_if_absent(self, key: str, value: Any) -> Any:
        with self._lock:
            return self._items.setdefault(key, value)


idempotency_registry = IdempotencyRegistry()
