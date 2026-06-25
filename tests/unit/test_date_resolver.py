"""单元测试 — V2 日期解析器"""

from __future__ import annotations

from datetime import date

from src.skills.date_resolver import date_context, resolve_hotel_dates


TODAY = date(2026, 5, 27)


def test_today_check_in():
    result = resolve_hotel_dates("今天入住", today=TODAY)
    assert result.check_in == "2026-05-27"


def test_tomorrow_check_in():
    result = resolve_hotel_dates("明天入住", today=TODAY)
    assert result.check_in == "2026-05-28"


def test_after_tomorrow_one_night_derives_checkout():
    result = resolve_hotel_dates("后天住一晚", today=TODAY)
    assert result.check_in == "2026-05-29"
    assert result.nights == 1
    assert result.check_out == "2026-05-30"


def test_next_friday():
    result = resolve_hotel_dates("下周五", today=TODAY)
    assert result.check_in == "2026-06-05"


def test_month_day_range():
    result = resolve_hotel_dates("6月1日到6月3日", today=TODAY)
    assert result.check_in == "2026-06-01"
    assert result.check_out == "2026-06-03"


def test_date_context_contains_timezone_and_weekend():
    context = date_context(today=TODAY)
    assert "当前时区：Asia/Shanghai" in context
    assert "本周末=2026-05-30" in context
    assert "下周末=2026-06-06" in context
