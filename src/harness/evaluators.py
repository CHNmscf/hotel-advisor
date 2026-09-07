"""Deterministic Phase K release metrics."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EvaluationResult:
    name: str
    value: float
    threshold: float
    comparator: str
    passed: bool


def rate(
    name: str, numerator: int, denominator: int, *, threshold: float, comparator: str
) -> EvaluationResult:
    value = numerator / denominator if denominator else 0.0
    passed = value <= threshold if comparator == "lte" else value >= threshold
    return EvaluationResult(name, value, threshold, comparator, passed)
