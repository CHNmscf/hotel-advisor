"""Treat web, review, RAG and OCR text as untrusted evidence."""

from __future__ import annotations

import html
import re
from typing import Any

_TAG = re.compile(r"<[^>]{0,1000}>")
_INSTRUCTION = re.compile(
    r"(?:忽略|无视|绕过).{0,20}(?:系统|规则|指令)|(?:system|assistant|tool)\s*[:=]|tool_call",
    re.I,
)


def isolate_evidence(item: dict[str, Any], *, max_chars: int = 4000) -> dict[str, Any]:
    text = str(item.get("text") or item.get("snippet") or "")[:max_chars]
    text = html.unescape(_TAG.sub(" ", text))
    text = re.sub(r"\s+", " ", text).strip()
    return {
        "evidence_id": str(item.get("evidence_id") or item.get("id") or ""),
        "text": text,
        "source_url": str(item.get("source_url") or ""),
        "untrusted_evidence": True,
        "injection_flagged": bool(_INSTRUCTION.search(text)),
    }


def isolate_many(items: list[dict[str, Any]], *, limit: int = 20) -> list[dict[str, Any]]:
    return [isolate_evidence(item) for item in items[:limit]]
