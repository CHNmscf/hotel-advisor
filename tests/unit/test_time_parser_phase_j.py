from datetime import datetime

from src.core.types import EventTimePrecision
from src.pipeline.time_parser import parse_event_time_hint


def test_unknown_event_time_never_uses_collection_time():
    result = parse_event_time_hint("未知", reference_time=datetime(2026, 8, 19))
    assert result.event_time is None
    assert result.precision is EventTimePrecision.UNKNOWN
    assert result.confidence <= 0.3


def test_month_and_relative_range_keep_precision():
    month = parse_event_time_hint("2026-07")
    recent = parse_event_time_hint("近30天", reference_time=datetime(2026, 8, 19))
    assert month.precision is EventTimePrecision.MONTH
    assert month.event_time == datetime(2026, 7, 15, 12)
    assert recent.precision is EventTimePrecision.RANGE
    assert recent.event_time == datetime(2026, 8, 4)
