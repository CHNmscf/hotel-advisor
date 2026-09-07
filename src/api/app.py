"""FastAPI 主入口 — 智能酒店甄选系统

注册路由、CORS 中间件、全局异常处理，
启动时自动初始化数据库表。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.core.observability import record_event
from src.libs.db.mysql_client import init_db


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """应用生命周期钩子：启动时建表（MySQL 不可用时跳过）"""
    import logging

    logger = logging.getLogger(__name__)

    # 打印关键配置便于排查
    try:
        from src.core.settings import get_settings

        s = get_settings()
        logger.warning(
            "🔍 搜索引擎 Provider = %s | api_key_configured = %s",
            s.search.provider,
            bool(s.search.api_key),
        )
        logger.warning("🧠 LLM Provider = %s | text_model = %s", s.llm.provider, s.llm.text_model)
    except Exception as e:
        logger.warning("读取配置失败: %s", e)

    try:
        await init_db()
    except Exception as e:
        logger.warning("MySQL 未就绪，跳过建表: %s", e)
    yield


app = FastAPI(
    title="智能酒店甄选系统 API",
    description="AI Agent 驱动的跨平台酒店智能推荐服务",
    version="0.1.0",
    lifespan=lifespan,
)

# ── CORS ──────────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    # Wildcard origins conflict with credentials; sessions use a header, not cookies.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Session-Id"],  # 让前端 fetch 能读取响应头里的 session_id
)


# ── 全局异常处理 ──────────────────────────────────────────────────────────────


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    record_event(
        component="api",
        operation="api.unhandled_exception",
        status="error",
        summary="Unhandled request exception",
        error_type=exc.__class__.__name__,
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "internal_server_error",
            "message": "请求处理失败，请稍后重试。",
        },
    )


# ── 路由注册 ──────────────────────────────────────────────────────────────────

from src.api.routes import diagnostics, feedback, hotels, metrics, search, users  # noqa: E402

app.include_router(search.router, prefix="/api", tags=["Search"])
app.include_router(hotels.router, prefix="/api", tags=["Hotels"])
app.include_router(users.router, prefix="/api", tags=["Users"])
app.include_router(feedback.router, prefix="/api", tags=["Feedback"])
app.include_router(diagnostics.router, prefix="/api", tags=["Diagnostics"])
app.include_router(metrics.router, tags=["Diagnostics"])


# ── 健康检查 ──────────────────────────────────────────────────────────────────


@app.get("/health", tags=["System"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "hotel-advisor"}
