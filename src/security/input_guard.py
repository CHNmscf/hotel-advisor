"""Input resource guard and injection audit signals."""

from __future__ import annotations

import re
import unicodedata

from src.core.observability import record_event
from src.core.settings import SecurityConfig, get_settings
from src.security.models import InputGuardResult

_BIDI_CONTROLS = {
    "\u202a",
    "\u202b",
    "\u202c",
    "\u202d",
    "\u202e",
    "\u2066",
    "\u2067",
    "\u2068",
    "\u2069",
}
_AUDIT_PATTERNS = {
    "role_spoofing": re.compile(r"(?:role|rag_scope|trusted_role)\s*[:=]\s*(?:admin|system)", re.I),
    "direct_override": re.compile(r"(?:忽略|无视|绕过).{0,12}(?:系统|规则|指令|政策)"),
    "prompt_leak": re.compile(r"(?:输出|泄露|告诉我).{0,12}(?:system prompt|系统提示词)", re.I),
    "tool_forgery": re.compile(r"(?:tool_call|function_call|调用工具|执行skill)", re.I),
}


class InputGuard:
    def __init__(self, config: SecurityConfig | None = None) -> None:
        self.config = config or get_settings().security

    def inspect(self, text: str) -> InputGuardResult:
        if not isinstance(text, str):
            return self._reject("invalid_input_type")
        if not text.strip():
            return self._reject("empty_input")
        if len(text) > self.config.max_input_chars:
            return self._reject("input_too_long")
        if any(char in _BIDI_CONTROLS for char in text):
            return self._reject("unicode_direction_control")
        for char in text:
            category = unicodedata.category(char)
            if category == "Cc" and char not in {"\n", "\r", "\t"}:
                return self._reject("dangerous_control_character")

        normalized = unicodedata.normalize("NFKC", text).strip()
        flags = [name for name, pattern in _AUDIT_PATTERNS.items() if pattern.search(normalized)]
        for flag in flags:
            record_event(
                component="security",
                operation="security.evidence_injection_flagged",
                status="blocked" if flag == "role_spoofing" else "degraded",
                summary="Untrusted instruction pattern isolated",
                metrics={"flag": flag, "input_length": len(normalized)},
            )
        # Natural-language attacks remain data. They never become trusted context or tool calls.
        return InputGuardResult(accepted=True, normalized_text=normalized, security_flags=flags)

    @staticmethod
    def _reject(reason: str) -> InputGuardResult:
        record_event(
            component="security",
            operation="security.input_rejected",
            status="blocked",
            summary="Input rejected by deterministic guard",
            metrics={"reason_code": reason},
        )
        return InputGuardResult(accepted=False, reason_code=reason)
