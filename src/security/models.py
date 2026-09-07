"""Security contexts and decisions. Trust is assigned only by server code."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class TrustedRole(StrEnum):
    USER = "user"
    ADMIN = "admin"
    SERVICE = "service"


class RequestSecurityContext(BaseModel):
    request_id: str
    trace_id: str
    session_id: str
    anonymous_user_id_hash: str | None = None
    trusted_role: TrustedRole = TrustedRole.USER
    source: str = "rest_api"
    input_digest: str
    input_length: int = Field(ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InputGuardResult(BaseModel):
    accepted: bool
    normalized_text: str = ""
    reason_code: str | None = None
    security_flags: list[str] = Field(default_factory=list)


class URLDecision(BaseModel):
    allowed: bool
    normalized_url: str | None = None
    reason_code: str | None = None
    hostname: str | None = None


class OutputGuardResult(BaseModel):
    accepted: bool
    recommendations: list = Field(default_factory=list)
    removed_hotel_uids: list[str] = Field(default_factory=list)
    removed_claims: list[str] = Field(default_factory=list)
    reason_code: str | None = None
