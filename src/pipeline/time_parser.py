"""评价事件时间解析器。

只使用标准库。无法可靠解析时返回 unknown，绝不以 collected_at 替代事件时间。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.core.types import EventTimePrecision


@dataclass(frozen=True)
class ParsedEventTime:
    event_time: datetime | None
    precision: EventTimePrecision
    confidence: float


def parse_event_time_hint(
    hint: str | None,
    *,
    reference_time: datetime | None = None,
) -> ParsedEventTime:
    """把常见日期或范围提示归一化为带精度和可信度的事件时间。"""

    if not hint or hint.strip() in {"未知", "unknown", "不详"}:
        return ParsedEventTime(None, EventTimePrecision.UNKNOWN, 0.2)

    text = hint.strip()
    ref = reference_time or datetime.now()

    try:
        iso_value = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return ParsedEventTime(iso_value, EventTimePrecision.EXACT, 0.98)
    except ValueError:
        pass

    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日"):
        try:
            return ParsedEventTime(datetime.strptime(text, fmt), EventTimePrecision.DAY, 0.95)
        except ValueError:
            pass

    month_match = re.fullmatch(r"(20\d{2})[-/.年](\d{1,2})月?", text)
    if month_match:
        year, month = map(int, month_match.groups())
        if 1 <= month <= 12:
            return ParsedEventTime(datetime(year, month, 15, 12), EventTimePrecision.MONTH, 0.8)

    quarter_match = re.search(r"(20\d{2})\s*(?:Q|年第?)([1-4一二三四])(?:季度)?", text, re.I)
    if quarter_match:
        q_map = {"一": 1, "二": 2, "三": 3, "四": 4}
        year = int(quarter_match.group(1))
        q_raw = quarter_match.group(2)
        quarter = q_map.get(q_raw, int(q_raw) if q_raw.isdigit() else 1)
        month = (quarter - 1) * 3 + 2
        return ParsedEventTime(datetime(year, month, 15, 12), EventTimePrecision.QUARTER, 0.7)

    recent_days = re.search(r"近\s*(\d+)\s*天", text)
    if recent_days:
        days = max(1, int(recent_days.group(1)))
        return ParsedEventTime(ref - timedelta(days=days / 2), EventTimePrecision.RANGE, 0.7)
    if "近一年" in text or "过去一年" in text:
        return ParsedEventTime(ref - timedelta(days=182), EventTimePrecision.RANGE, 0.55)
    if "近半年" in text or "过去半年" in text:
        return ParsedEventTime(ref - timedelta(days=91), EventTimePrecision.RANGE, 0.6)

    return ParsedEventTime(None, EventTimePrecision.UNKNOWN, 0.2)
