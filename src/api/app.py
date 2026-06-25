"""FastAPI 主入口 — 智能酒店甄选系统

注册路由、CORS 中间件、全局异常处理，
启动时自动初始化数据库表。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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
        key_preview = (s.search.api_key[:8] + "...") if s.search.api_key else "(空)"
        logger.warning("🔍 搜索引擎 Provider = %s | api_key = %s", s.search.provider, key_preview)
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
    allow_credentials=False,   # allow_origins=["*"] 与 credentials=True 互斥；session 走 header 无需 cookie
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Session-Id"],  # 让前端 fetch 能读取响应头里的 session_id
)


# ── 全局异常处理 ──────────────────────────────────────────────────────────────


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={
            "error": "internal_server_error",
            "message": str(exc),
        },
    )


# ── 路由注册 ──────────────────────────────────────────────────────────────────

from src.api.routes import diagnostics, hotels, metrics, search, users  # noqa: E402

app.include_router(search.router, prefix="/api", tags=["Search"])
app.include_router(hotels.router, prefix="/api", tags=["Hotels"])
app.include_router(users.router, prefix="/api", tags=["Users"])
app.include_router(diagnostics.router, prefix="/api", tags=["Diagnostics"])
app.include_router(metrics.router, tags=["Diagnostics"])


# ── 健康检查 ──────────────────────────────────────────────────────────────────


@app.get("/health", tags=["System"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "hotel-advisor"}
