"""Provider-scoped circuit breaker."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass
class _Circuit:
    failures: int = 0
    state: str = "closed"
    opened_at: float = 0.0


class CircuitBreaker:
    def __init__(
        self, failure_threshold: int = 3, recovery_seconds: float = 30, *, clock=time.monotonic
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self.clock = clock
        self._items: dict[str, _Circuit] = {}
        self._lock = threading.RLock()

    def allow(self, key: str) -> bool:
        with self._lock:
            circuit = self._items.setdefault(key, _Circuit())
            if (
                circuit.state == "open"
                and self.clock() - circuit.opened_at >= self.recovery_seconds
            ):
                circuit.state = "half_open"
                return True
            return circuit.state != "open"

    def success(self, key: str) -> None:
        with self._lock:
            self._items[key] = _Circuit()

    def failure(self, key: str) -> None:
        with self._lock:
            circuit = self._items.setdefault(key, _Circuit())
            circuit.failures += 1
            if circuit.failures >= self.failure_threshold or circuit.state == "half_open":
                circuit.state = "open"
                circuit.opened_at = self.clock()

    def state(self, key: str) -> str:
        with self._lock:
            return self._items.get(key, _Circuit()).state


circuit_breaker = CircuitBreaker()
