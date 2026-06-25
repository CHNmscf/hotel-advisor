"""User preference request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator


MAX_LIST_LENGTHS = {
    "brand_preference": 20,
    "location_preference": 50,
    "facility_preference": 50,
    "ota_preference": 20,
    "negative_preference": 50,
}


def _strip_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class UserPreferenceUpdate(BaseModel):
    """Explicit hotel user profile saved from the preference page."""

    budget_min: Optional[int] = Field(default=None, ge=0)
    budget_max: Optional[int] = Field(default=None, ge=0)
    style_preference: Optional[str] = Field(default=None, max_length=64)
    brand_preference: list[str] = Field(default_factory=list)
    scenario: Optional[str] = Field(default=None, max_length=64)
    location_preference: list[str] = Field(default_factory=list)
    facility_preference: list[str] = Field(default_factory=list)
    ota_preference: list[str] = Field(default_factory=list)
    negative_preference: list[str] = Field(default_factory=list)

    @field_validator("style_preference", "scenario", mode="before")
    @classmethod
    def _clean_short_text(cls, value: str | None) -> str | None:
        return _strip_or_none(value)

    @field_validator(
        "brand_preference",
        "location_preference",
        "facility_preference",
        "ota_preference",
        "negative_preference",
        mode="before",
    )
    @classmethod
    def _clean_list(cls, value: list[str] | None, info) -> list[str]:
        if value is None:
            return []
        limit = MAX_LIST_LENGTHS[info.field_name]
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str):
                continue
            item = item.strip()
            if not item:
                continue
            cleaned.append(item[:64])
        return cleaned[:limit]

    @model_validator(mode="after")
    def _validate_budget_range(self) -> "UserPreferenceUpdate":
        if (
            self.budget_min is not None
            and self.budget_max is not None
            and self.budget_min > self.budget_max
        ):
            raise ValueError("budget_min must be less than or equal to budget_max")
        return self


class HotelUserProfile(UserPreferenceUpdate):
    """Stored explicit profile returned by the API."""

    source: str = "explicit"
    updated_at: Optional[datetime] = None


class UserPreferenceResponse(BaseModel):
    """GET /api/users/{user_id}/preferences response."""

    user_id: str
    preferences: Optional[HotelUserProfile] = None


class UserPreferenceSaveResponse(BaseModel):
    """PUT /api/users/{user_id}/preferences response."""

    success: bool
    message: str
    updated_at: datetime


class UserPreferenceClearResponse(BaseModel):
    """DELETE /api/users/{user_id}/preferences response."""

    success: bool
    message: str
