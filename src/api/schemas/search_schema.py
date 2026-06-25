"""搜索相关的请求/响应 Pydantic 模型"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from src.core.types import Recommendation


class SearchRequest(BaseModel):
    """搜索请求体"""

    query: str = Field(description="用户自然语言描述")
    user_id: Optional[str] = Field(default=None, description="用户 ID（可选）")
    session_id: Optional[str] = Field(default=None, description="会话 ID（Phase F 多轮对话）")


class SearchResponse(BaseModel):
    """搜索响应体"""

    query_id: str
    trace_id: Optional[str] = None
    status: str
    message: str = ""
    check_in: Optional[str] = None
    check_out: Optional[str] = None
    date_source: Optional[str] = None
    profile_used: bool = False
    profile_error: bool = False
    profile_error_message: Optional[str] = None
    merged_intent: dict = Field(default_factory=dict)
    merge_sources: dict[str, str] = Field(default_factory=dict)
    recommendations: list[Recommendation] = Field(default_factory=list)


class ClarifyRequest(BaseModel):
    """追问请求体"""

    query_id: str = Field(description="原始搜索请求 ID")
    answer: str = Field(description="用户对追问的回答")


class ClarifyResponse(BaseModel):
    """追问响应体"""

    query_id: str
    trace_id: Optional[str] = None
    status: str
    message: str = ""
    check_in: Optional[str] = None
    check_out: Optional[str] = None
    date_source: Optional[str] = None
    profile_used: bool = False
    profile_error: bool = False
    profile_error_message: Optional[str] = None
    merged_intent: dict = Field(default_factory=dict)
    merge_sources: dict[str, str] = Field(default_factory=dict)
    recommendations: list[Recommendation] = Field(default_factory=list)
