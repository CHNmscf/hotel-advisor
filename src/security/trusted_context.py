"""Create server-owned request security context."""

from __future__ import annotations

import hashlib

from src.security.models import RequestSecurityContext, TrustedRole


def build_security_context(
    *,
    request_id: str,
    trace_id: str,
    session_id: str,
    raw_text: str,
    user_id: str | None = None,
    source: str = "rest_api",
    trusted_role: TrustedRole = TrustedRole.USER,
) -> RequestSecurityContext:
    return RequestSecurityContext(
        request_id=request_id,
        trace_id=trace_id,
        session_id=session_id,
        anonymous_user_id_hash=(
            hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:16] if user_id else None
        ),
        trusted_role=trusted_role,
        source=source,
        input_digest=hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:16],
        input_length=len(raw_text),
    )
