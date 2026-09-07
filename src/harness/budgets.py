"""Atomic per-run budget accounting."""

from __future__ import annotations

import threading

from src.harness.models import ExecutionBudget


class BudgetExceededError(RuntimeError):
    pass


class BudgetTracker:
    _RESOURCE_FIELDS = {
        "text_model": "text_model_calls",
        "embedding": "embedding_calls",
        "search": "search_calls",
        "online_vision": "online_vision_calls",
        "input_tokens": "max_input_tokens",
        "output_tokens": "max_output_tokens",
    }

    def __init__(self, budget: ExecutionBudget) -> None:
        self.budget = budget.model_copy(deep=True)
        self._remaining = budget.model_dump()
        self._spent_cost = 0.0
        self._lock = threading.RLock()

    def consume(self, resource: str, amount: int = 1) -> int:
        field = self._RESOURCE_FIELDS.get(resource)
        if field is None:
            raise ValueError(f"unknown budget resource: {resource}")
        if amount < 0:
            raise ValueError("budget amount must be non-negative")
        with self._lock:
            remaining = int(self._remaining[field])
            if remaining < amount:
                raise BudgetExceededError(f"{resource}_budget_exhausted")
            self._remaining[field] = remaining - amount
            return int(self._remaining[field])

    def consume_cost(self, amount: float) -> float:
        if amount < 0:
            raise ValueError("cost must be non-negative")
        with self._lock:
            if self._spent_cost + amount > self.budget.estimated_cost_limit + 1e-12:
                raise BudgetExceededError("estimated_cost_budget_exhausted")
            self._spent_cost += amount
            return self._spent_cost

    def snapshot(self) -> dict:
        with self._lock:
            return {**self._remaining, "spent_cost": round(self._spent_cost, 8)}


class RunBudgetRegistry:
    def __init__(self, max_runs: int = 1000) -> None:
        self._items: dict[str, BudgetTracker] = {}
        self._order: list[str] = []
        self._max_runs = max_runs
        self._lock = threading.RLock()

    def get_or_create(self, run_id: str, budget: ExecutionBudget) -> BudgetTracker:
        with self._lock:
            if run_id not in self._items:
                self._items[run_id] = BudgetTracker(budget)
                self._order.append(run_id)
                while len(self._order) > self._max_runs:
                    expired = self._order.pop(0)
                    self._items.pop(expired, None)
            return self._items[run_id]


budget_registry = RunBudgetRegistry()
