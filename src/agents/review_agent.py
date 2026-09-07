"""Review Agent — Phase J 在线只读动态信誉快照。"""

from __future__ import annotations

import logging
from typing import Any

from src.agents.state import AgentState
from src.reputation.snapshot_repository import get_reputation_repository

logger = logging.getLogger(__name__)


async def review_agent_node(state: AgentState) -> dict[str, Any]:
    """读取离线快照；缺失时显式降级，不在请求链路遍历全部证据。"""
    candidates = state.get("candidates", [])
    if not candidates:
        logger.warning("Review Agent: no candidates to score")
        return {"review_scores": {}}

    repository = get_reputation_repository()
    snapshots = {}
    review_scores: dict[str, float] = {}
    degradations: dict[str, list[str]] = {}
    for hotel in candidates:
        snapshot = repository.get_latest(hotel.id)
        if snapshot:
            snapshots[hotel.id] = snapshot
            if snapshot.dynamic_reputation_score is not None:
                review_scores[hotel.id] = snapshot.dynamic_reputation_score
        else:
            degradations[hotel.id] = ["reputation_snapshot_missing"]

    logger.info("Review Agent: loaded %d reputation snapshots", len(snapshots))
    return {
        "review_scores": review_scores,
        "reputation_snapshots": snapshots,
        "degradation_by_hotel": degradations,
    }
