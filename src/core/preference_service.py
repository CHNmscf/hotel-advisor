"""Preference persistence service for anonymous explicit user profiles."""

from __future__ import annotations

import logging
import re
from datetime import datetime

from sqlalchemy import delete, select

from src.api.schemas.user_schema import HotelUserProfile, UserPreferenceUpdate
from src.libs.db.models import UserPreferenceModel
from src.libs.db.mysql_client import AsyncSessionFactory

logger = logging.getLogger(__name__)

USER_ID_RE = re.compile(r"^anon_[A-Za-z0-9_-]{8,75}$")


class PreferenceService:
    """Read, upsert, and clear explicit hotel preferences."""

    @staticmethod
    def validate_user_id(user_id: str) -> str:
        user_id = (user_id or "").strip()
        if len(user_id) > 80 or not USER_ID_RE.match(user_id):
            raise ValueError("invalid anonymous user_id")
        return user_id

    @staticmethod
    def _require_db():
        if AsyncSessionFactory is None:
            raise RuntimeError("database unavailable")
        return AsyncSessionFactory

    @staticmethod
    def _model_to_profile(model: UserPreferenceModel) -> HotelUserProfile:
        return HotelUserProfile(
            budget_min=model.budget_min,
            budget_max=model.budget_max,
            style_preference=model.style_preference,
            brand_preference=model.brand_preference or [],
            scenario=model.scenario,
            location_preference=model.location_preference or [],
            facility_preference=model.facility_preference or [],
            ota_preference=model.ota_preference or [],
            negative_preference=model.negative_preference or [],
            source=model.source or "explicit",
            updated_at=model.updated_at,
        )

    async def get_preferences(self, user_id: str) -> HotelUserProfile | None:
        user_id = self.validate_user_id(user_id)
        session_factory = self._require_db()
        async with session_factory() as session:
            result = await session.execute(
                select(UserPreferenceModel).where(UserPreferenceModel.user_id == user_id)
            )
            model = result.scalar_one_or_none()
            return self._model_to_profile(model) if model else None

    async def update_preferences(
        self,
        user_id: str,
        preferences: UserPreferenceUpdate,
    ) -> HotelUserProfile:
        user_id = self.validate_user_id(user_id)
        session_factory = self._require_db()
        async with session_factory() as session:
            try:
                result = await session.execute(
                    select(UserPreferenceModel).where(UserPreferenceModel.user_id == user_id)
                )
                model = result.scalar_one_or_none()
                if model is None:
                    model = UserPreferenceModel(user_id=user_id, source="explicit")
                    session.add(model)

                data = preferences.model_dump()
                for field, value in data.items():
                    setattr(model, field, value)
                model.source = "explicit"
                model.updated_at = datetime.utcnow()

                await session.commit()
                await session.refresh(model)
                return self._model_to_profile(model)
            except Exception:
                await session.rollback()
                logger.warning("Failed to upsert preferences for %s", user_id, exc_info=True)
                raise

    async def clear_preferences(self, user_id: str) -> None:
        user_id = self.validate_user_id(user_id)
        session_factory = self._require_db()
        async with session_factory() as session:
            try:
                await session.execute(
                    delete(UserPreferenceModel).where(UserPreferenceModel.user_id == user_id)
                )
                await session.commit()
            except Exception:
                await session.rollback()
                logger.warning("Failed to clear preferences for %s", user_id, exc_info=True)
                raise
