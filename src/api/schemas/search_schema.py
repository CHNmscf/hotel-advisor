"""搜索相关的请求/响应 Pydantic 模型"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from src.core.types import Hotel, Recommendation


class SearchRequest(BaseModel):
    """搜索请求体"""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000, description="用户自然语言描述")
    user_id: str | None = Field(default=None, description="用户 ID（可选）")
    session_id: str | None = Field(default=None, description="会话 ID（Phase F 多轮对话）")


class SearchResponse(BaseModel):
    """搜索响应体"""

    query_id: str
    trace_id: str | None = None
    status: str
    message: str = ""
    check_in: str | None = None
    check_out: str | None = None
    date_source: str | None = None
    profile_used: bool = False
    profile_error: bool = False
    profile_error_message: str | None = None
    merged_intent: dict = Field(default_factory=dict)
    merge_sources: dict[str, str] = Field(default_factory=dict)
    phase_k_status: str | None = None
    run_id: str | None = None
    constraint_summary: dict = Field(default_factory=dict)
    unverified_candidates: list[Hotel] = Field(default_factory=list)
    intent_action: dict = Field(default_factory=dict)
    recommendations: list[Recommendation] = Field(default_factory=list)


class ClarifyRequest(BaseModel):
    """追问请求体"""

    query_id: str = Field(description="原始搜索请求 ID")
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=2000, description="用户对追问的回答")


class ClarifyResponse(BaseModel):
    """追问响应体"""

    query_id: str
    trace_id: str | None = None
    status: str
    message: str = ""
    check_in: str | None = None
    check_out: str | None = None
    date_source: str | None = None
    profile_used: bool = False
    profile_error: bool = False
    profile_error_message: str | None = None
    merged_intent: dict = Field(default_factory=dict)
    merge_sources: dict[str, str] = Field(default_factory=dict)
    phase_k_status: str | None = None
    run_id: str | None = None
    constraint_summary: dict = Field(default_factory=dict)
    unverified_candidates: list[Hotel] = Field(default_factory=list)
    intent_action: dict = Field(default_factory=dict)
    recommendations: list[Recommendation] = Field(default_factory=list)
