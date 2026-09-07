"""酒店意图日期归一化工具。

只使用 Python 标准库，覆盖 V2 SPEC 要求的高置信中文日期表达。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TIMEZONE = "Asia/Shanghai"

_WEEKDAY_MAP = {
    "一": 0,
    "二": 1,
    "三": 2,
    "四": 3,
    "五": 4,
    "六": 5,
    "日": 6,
    "天": 6,
}

_CHINESE_NUMBERS = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}


@dataclass(frozen=True)
class DateResolution:
    """日期解析结果：入住日期、离店日期、入住晚数。"""

    check_in: str | None = None
    check_out: str | None = None
    nights: int | None = None


def shanghai_today() -> date:
    """返回 Asia/Shanghai 时区下的当前日期。"""

    return datetime.now(ZoneInfo(TIMEZONE)).date()


def derive_check_out(check_in: str | None, nights: int | None) -> str | None:
    """根据入住日期和入住晚数推导离店日期。"""

    if not check_in or not nights or nights <= 0:
        return None
    try:
        day = date.fromisoformat(check_in)
    except ValueError:
        return None
    return (day + timedelta(days=nights)).isoformat()


def date_context(today: date | None = None) -> str:
    """生成注入 LLM Prompt 的当前日期上下文。"""

    ref = today or shanghai_today()
    return "\n".join(
        [
            f"当前日期：{ref.isoformat()}",
            f"当前时区：{TIMEZONE}",
            f"今天={ref.isoformat()}",
            f"明天={(ref + timedelta(days=1)).isoformat()}",
            f"后天={(ref + timedelta(days=2)).isoformat()}",
            f"本周末={_next_weekday(ref, 5, force_next_week=False).isoformat()}",
            f"下周末={_next_weekday(ref, 5, force_next_week=True).isoformat()}",
        ]
    )


def resolve_hotel_dates(text: str, today: date | None = None) -> DateResolution:
    """解析 V2 支持的中文日期和入住晚数表达。"""

    ref = today or shanghai_today()
    check_in: str | None = None
    check_out: str | None = None
    nights = _parse_nights(text)

    range_result = _parse_date_range(text, ref)
    if range_result:
        check_in, check_out = range_result
    else:
        single = _parse_single_date(text, ref)
        if single:
            check_in = single.isoformat()

    if check_in and nights and not check_out:
        check_out = derive_check_out(check_in, nights)

    return DateResolution(check_in=check_in, check_out=check_out, nights=nights)


def _parse_nights(text: str) -> int | None:
    match = re.search(r"住\s*([一二两三四五六七八九十\d]+)\s*晚", text)
    if not match:
        return None
    value = match.group(1)
    if value.isdigit():
        nights = int(value)
    else:
        nights = _CHINESE_NUMBERS.get(value)
    return nights if nights and nights > 0 else None


def _parse_date_range(text: str, ref: date) -> tuple[str, str] | None:
    month_day = r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?"
    match = re.search(month_day + r"\s*(?:到|至|-|~)\s*" + month_day, text)
    if match:
        start = _date_from_month_day(int(match.group(1)), int(match.group(2)), ref)
        end = _date_from_month_day(int(match.group(3)), int(match.group(4)), ref)
        if end <= start:
            end = date(end.year + 1, end.month, end.day)
        return start.isoformat(), end.isoformat()

    dotted = r"(\d{1,2})[./](\d{1,2})"
    match = re.search(dotted + r"\s*(?:到|至|-|~)\s*" + dotted, text)
    if match:
        start = _date_from_month_day(int(match.group(1)), int(match.group(2)), ref)
        end = _date_from_month_day(int(match.group(3)), int(match.group(4)), ref)
        if end <= start:
            end = date(end.year + 1, end.month, end.day)
        return start.isoformat(), end.isoformat()

    return None


def _parse_single_date(text: str, ref: date) -> date | None:
    if "后天" in text:
        return ref + timedelta(days=2)
    if "明天" in text:
        return ref + timedelta(days=1)
    if "今天" in text:
        return ref

    if "下周末" in text:
        return _next_weekday(ref, 5, force_next_week=True)
    if "这周末" in text or "本周末" in text:
        return _next_weekday(ref, 5, force_next_week=False)

    match = re.search(r"(下|本|这)?\s*周([一二三四五六日天])", text)
    if match:
        return _next_weekday(
            ref,
            _WEEKDAY_MAP[match.group(2)],
            force_next_week=match.group(1) == "下",
        )

    match = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?", text)
    if match:
        return _date_from_month_day(int(match.group(1)), int(match.group(2)), ref)

    match = re.search(r"(?<!\d)(\d{1,2})[./](\d{1,2})(?!\d)", text)
    if match:
        return _date_from_month_day(int(match.group(1)), int(match.group(2)), ref)

    return None


def _date_from_month_day(month: int, day: int, ref: date) -> date:
    resolved = date(ref.year, month, day)
    if resolved < ref:
        resolved = date(ref.year + 1, month, day)
    return resolved


def _next_weekday(ref: date, target_weekday: int, *, force_next_week: bool) -> date:
    if force_next_week:
        start_of_next_week = ref + timedelta(days=(7 - ref.weekday()))
        return start_of_next_week + timedelta(days=target_weekday)
    days_ahead = target_weekday - ref.weekday()
    if days_ahead < 0:
        days_ahead += 7
    return ref + timedelta(days=days_ahead)
