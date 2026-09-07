"""Deterministic policy replay helpers and redacted provider cassettes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from src.security.redaction import redact

_VOLATILE_KEYS = {
    "decision_id",
    "run_id",
    "node_run_id",
    "checkpoint_id",
    "created_at",
    "decided_at",
    "timestamp",
    "duration_ms",
}


def canonical_policy_payload(value: Any) -> Any:
    encoded = jsonable_encoder(value)
    if isinstance(encoded, dict):
        return {
            key: canonical_policy_payload(item)
            for key, item in sorted(encoded.items())
            if key not in _VOLATILE_KEYS
        }
    if isinstance(encoded, list):
        return [canonical_policy_payload(item) for item in encoded]
    return encoded


def policy_digest(value: Any) -> str:
    payload = json.dumps(canonical_policy_payload(value), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ProviderCassette(BaseModel):
    provider: str
    operation: str
    model: str
    request_schema_digest: str
    request: dict = Field(default_factory=dict)
    response: dict = Field(default_factory=dict)
    status: int = 200
    headers: dict[str, str] = Field(default_factory=dict)
    latency_ms: float = 0
    tokens: int = 0
    cost: float = 0
    recorded_at: str

    def redacted(self) -> ProviderCassette:
        return self.model_copy(
            update={
                "request": redact(self.request),
                "response": redact(self.response),
                "headers": {
                    key: value
                    for key, value in self.headers.items()
                    if key.lower() in {"content-type", "retry-after", "x-request-id"}
                },
            }
        )

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.redacted().model_dump_json(indent=2), encoding="utf-8")
