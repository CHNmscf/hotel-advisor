"""全局测试 Fixtures"""

from __future__ import annotations

import json
import uuid

import pytest

from src.core.observability import read_events, test_report_path, utc_now_iso
from src.core.types import (
    Hotel,
    HotelPrice,
    ParsedIntent,
    Platform,
    TravelScenario,
)


def _component_from_nodeid(nodeid: str) -> str:
    if "/unit/" in nodeid or "\\unit\\" in nodeid:
        return "unit"
    if "/integration/" in nodeid or "\\integration\\" in nodeid:
        return "integration"
    if "/e2e/" in nodeid or "\\e2e\\" in nodeid:
        return "e2e"
    if "/golden/" in nodeid or "\\golden\\" in nodeid:
        return "golden"
    return "unknown"


def pytest_configure(config):
    config._hotel_diag_tests = []
    config._hotel_diag_started_at = utc_now_iso()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call":
        return

    status = "passed" if report.passed else "failed" if report.failed else "skipped"
    item.config._hotel_diag_tests.append(
        {
            "test_id": uuid.uuid5(uuid.NAMESPACE_URL, report.nodeid).hex[:12],
            "nodeid": report.nodeid,
            "component": _component_from_nodeid(report.nodeid),
            "status": status,
            "duration_ms": round(float(getattr(report, "duration", 0.0)) * 1000, 2),
            "error_type": call.excinfo.typename if call.excinfo else None,
            "error_message": str(call.excinfo.value)[:500] if call.excinfo else None,
        }
    )


def pytest_sessionfinish(session, exitstatus):
    tests = getattr(session.config, "_hotel_diag_tests", [])
    summary = {
        "passed": sum(1 for test in tests if test["status"] == "passed"),
        "failed": sum(1 for test in tests if test["status"] == "failed"),
        "skipped": sum(1 for test in tests if test["status"] == "skipped"),
        "total": len(tests),
    }
    by_component: dict[str, dict[str, int]] = {}
    for test in tests:
        bucket = by_component.setdefault(test["component"], {"passed": 0, "failed": 0, "skipped": 0})
        bucket[test["status"]] += 1

    payload = {
        "run_id": uuid.uuid4().hex[:12],
        "status": "failed" if exitstatus else "passed",
        "started_at": getattr(session.config, "_hotel_diag_started_at", None),
        "finished_at": utc_now_iso(),
        "summary": summary,
        "by_component": by_component,
        "tests": tests,
        "events": read_events(limit=100),
    }

    path = test_report_path()
    path.mkdir(parents=True, exist_ok=True)
    (path / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture
def sample_intent() -> ParsedIntent:
    """标准意图解析结果"""
    return ParsedIntent(
        location="上海外滩",
        check_in="2026-06-01",
        nights=1,
        budget_max=500.0,
        style_preference="现代简约",
        scenario=TravelScenario.LEISURE,
        extra_requirements=["含早餐"],
    )


@pytest.fixture
def sample_intent_incomplete() -> ParsedIntent:
    """不完整的意图（缺少地点）"""
    return ParsedIntent(
        budget_max=500.0,
        style_preference="现代简约",
    )


@pytest.fixture
def sample_hotel() -> Hotel:
    """标准酒店数据"""
    return Hotel(
        id="hotel_001",
        name="上海外滩亚朵酒店",
        address="上海市黄浦区中山东一路XX号",
        city="上海",
        brand="亚朵",
        star=4,
        rating=4.7,
        image_urls=["https://example.com/room1.jpg"],
        prices=[
            HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=459.0),
            HotelPrice(platform=Platform.MEITUAN, room_type="大床房", price=439.0),
            HotelPrice(platform=Platform.DOUYIN, room_type="大床房", price=399.0),
        ],
        tags=["近地铁", "含早餐", "江景"],
    )


@pytest.fixture
def sample_hotels(sample_hotel: Hotel) -> list[Hotel]:
    """多家酒店列表"""
    return [
        sample_hotel,
        Hotel(
            id="hotel_002",
            name="上海和平饭店",
            address="上海市黄浦区南京东路XX号",
            city="上海",
            brand="和平饭店",
            star=5,
            rating=4.9,
            prices=[
                HotelPrice(platform=Platform.CTRIP, room_type="豪华大床房", price=1200.0),
            ],
            tags=["地标建筑", "外滩景观"],
        ),
        Hotel(
            id="hotel_003",
            name="全季酒店(上海外滩店)",
            address="上海市黄浦区四川中路XX号",
            city="上海",
            brand="全季",
            star=3,
            rating=4.3,
            prices=[
                HotelPrice(platform=Platform.MEITUAN, room_type="标准间", price=299.0),
                HotelPrice(platform=Platform.DOUYIN, room_type="标准间", price=279.0),
            ],
            tags=["近地铁", "经济实惠"],
        ),
    ]
