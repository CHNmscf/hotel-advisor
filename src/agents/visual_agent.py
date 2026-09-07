"""Visual Agent — Phase J 在线只读离线 VisualAssessment 快照。"""

from __future__ import annotations

import logging
from typing import Any

from src.agents.state import AgentState
from src.visual.repository import get_visual_repository

logger = logging.getLogger(__name__)


async def visual_agent_node(state: AgentState) -> dict[str, Any]:
    """读取视觉 V2 快照；缺失时返回数据缺口，不填中性分。"""
    candidates = state.get("candidates", [])
    if not candidates:
        logger.warning("Visual Agent: no candidates to score")
        return {"visual_scores": {}}

    repository = get_visual_repository()
    assessments = {}
    visual_scores: dict[str, float] = {}
    degradations: dict[str, list[str]] = {}
    for hotel in candidates:
        assessment = repository.get_latest(hotel.id)
        if assessment:
            assessments[hotel.id] = assessment
            if assessment.visual_quality_score is not None:
                visual_scores[hotel.id] = assessment.visual_quality_score
        else:
            degradations[hotel.id] = ["visual_assessment_missing"]

    logger.info("Visual Agent: loaded %d visual snapshots", len(assessments))
    return {
        "visual_scores": visual_scores,
        "visual_assessments": assessments,
        "degradation_by_hotel": degradations,
    }
