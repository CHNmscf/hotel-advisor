import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.agents.graph import build_graph
from src.api.app import app
from src.core.hotel_catalog import resolve_launch_hotel
from src.core.settings import PROJECT_ROOT, get_settings
from src.core.types import RecommendationDecision
from src.decision.repository import get_decision_repository


def test_launch_catalog_has_configured_nanchang_range():
    cfg = get_settings()
    seed_dir = PROJECT_ROOT / cfg.evidence_pipeline.seed_hotels_path
    hotels = []
    for path in Path(seed_dir).glob("*.json"):
        hotels.extend(json.loads(path.read_text(encoding="utf-8")))
    nanchang = [item for item in hotels if item["city"] == cfg.release_scope.launch_city]
    assert cfg.release_scope.launch_hotel_min <= len(nanchang) <= cfg.release_scope.launch_hotel_max


def test_graph_does_not_register_price_agent_when_price_aggregation_is_disabled():
    assert get_settings().release_scope.price_aggregation is False
    graph = build_graph()
    assert "price_agent" not in graph.nodes


def test_launch_catalog_entity_resolution_blocks_other_cities():
    assert resolve_launch_hotel("南昌八一广场亚朵酒店", "南昌") is not None
    assert resolve_launch_hotel("上海外滩亚朵酒店", "上海") is None


def test_recommendation_feedback_requires_audited_decision():
    decision = RecommendationDecision(decision_id="phase-j-feedback", hotel_uid="h1", rank=1)
    get_decision_repository().save_many([decision])
    client = TestClient(app)
    ok = client.post(
        "/api/recommendations/phase-j-feedback/feedback",
        json={"event_type": "recommendation_helpful"},
    )
    missing = client.post(
        "/api/recommendations/not-found/feedback",
        json={"event_type": "outbound_click"},
    )
    assert ok.status_code == 200
    assert "不会" in ok.json()["message"]
    assert missing.status_code == 404


def test_recommendation_feedback_cannot_cross_session_boundary():
    decision = RecommendationDecision(
        decision_id="phase-k-session-feedback",
        hotel_uid="h1",
        rank=1,
        session_id="session-owner-000001",
    )
    get_decision_repository().save_many([decision])
    client = TestClient(app)

    denied = client.post(
        "/api/recommendations/phase-k-session-feedback/feedback",
        headers={"X-Session-Id": "session-attacker-0001"},
        json={"event_type": "recommendation_helpful"},
    )
    allowed = client.post(
        "/api/recommendations/phase-k-session-feedback/feedback",
        headers={"X-Session-Id": "session-owner-000001"},
        json={"event_type": "recommendation_helpful"},
    )

    assert denied.status_code == 404
    assert allowed.status_code == 200
