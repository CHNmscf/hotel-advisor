"""Total and child deadlines using an injectable monotonic clock."""

from __future__ import annotations

import time


class Deadline:
    def __init__(self, total_ms: int, *, clock=time.monotonic) -> None:
        self._clock = clock
        self._end = clock() + total_ms / 1000

    @property
    def remaining_ms(self) -> int:
        return max(0, int((self._end - self._clock()) * 1000))

    def child_timeout_seconds(self, requested_ms: int) -> float:
        remaining = self.remaining_ms
        if remaining <= 0:
            raise TimeoutError("total_deadline_exhausted")
        return min(requested_ms, remaining) / 1000
