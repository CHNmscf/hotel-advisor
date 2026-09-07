"""User preference routes."""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException

from src.api.schemas.user_schema import (
    UserPreferenceClearResponse,
    UserPreferenceResponse,
    UserPreferenceSaveResponse,
    UserPreferenceUpdate,
)
from src.core.preference_service import PreferenceService

logger = logging.getLogger(__name__)
router = APIRouter()

preference_service = PreferenceService()


def _bad_user_id(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/users/{user_id}/preferences", response_model=UserPreferenceResponse)
async def get_preferences(user_id: str) -> UserPreferenceResponse:
    """Return saved explicit preferences for an anonymous user."""
    try:
        preferences = await preference_service.get_preferences(user_id)
    except ValueError as exc:
        raise _bad_user_id(exc) from exc
    except Exception as exc:
        logger.warning("Failed to load preferences for %s", user_id, exc_info=True)
        raise HTTPException(status_code=503, detail="failed to load preferences") from exc
    return UserPreferenceResponse(user_id=user_id, preferences=preferences)


@router.put("/users/{user_id}/preferences", response_model=UserPreferenceSaveResponse)
async def update_preferences(
    user_id: str,
    request: UserPreferenceUpdate,
) -> UserPreferenceSaveResponse:
    """Upsert explicit preferences for an anonymous user."""
    try:
        profile = await preference_service.update_preferences(user_id, request)
    except ValueError as exc:
        raise _bad_user_id(exc) from exc
    except Exception as exc:
        logger.warning("Failed to persist preferences for %s", user_id, exc_info=True)
        raise HTTPException(status_code=503, detail="failed to save preferences") from exc

    return UserPreferenceSaveResponse(
        success=True,
        message="Preferences saved successfully",
        updated_at=profile.updated_at or datetime.utcnow(),
    )


@router.delete("/users/{user_id}/preferences", response_model=UserPreferenceClearResponse)
async def clear_preferences(user_id: str) -> UserPreferenceClearResponse:
    """Physically delete explicit preferences, keeping the browser anonymous ID."""
    try:
        await preference_service.clear_preferences(user_id)
    except ValueError as exc:
        raise _bad_user_id(exc) from exc
    except Exception as exc:
        logger.warning("Failed to clear preferences for %s", user_id, exc_info=True)
        raise HTTPException(status_code=503, detail="failed to clear preferences") from exc

    return UserPreferenceClearResponse(
        success=True,
        message="Preferences cleared successfully",
    )


@router.get("/users/{user_id}/history")
async def get_history(user_id: str) -> dict:
    """Return search/recommendation history."""
    return {"user_id": user_id, "history": []}
