"""MySQL 数据库连接管理 — 异步 + 同步双引擎

提供 AsyncSession 用于 FastAPI 路由，
提供同步 engine 用于初始化建表等一次性操作。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from src.core.settings import get_settings


class Base(DeclarativeBase):
    """ORM 基类，所有模型均继承此类"""
    pass


# ── 引擎 & Session 工厂 ──────────────────────────────────────────────────────

_settings = get_settings()

try:
    async_engine = create_async_engine(
        _settings.database.async_url,
        echo=False,
        pool_size=5,
        max_overflow=10,
        pool_recycle=3600,
    )

    sync_engine = create_engine(
        _settings.database.sync_url,
        echo=False,
        pool_size=5,
        max_overflow=10,
        pool_recycle=3600,
    )

    AsyncSessionFactory = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
except Exception:
    import logging
    logging.getLogger(__name__).warning("MySQL 连接配置失败，数据库功能不可用")
    async_engine = None  # type: ignore
    sync_engine = None  # type: ignore
    AsyncSessionFactory = None  # type: ignore


# ── 依赖注入 ──────────────────────────────────────────────────────────────────


@asynccontextmanager
async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI Depends 使用的异步 session 上下文管理器"""
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ── 初始化 ────────────────────────────────────────────────────────────────────


async def init_db() -> None:
    """创建所有 ORM 表（异步），启动时调用一次"""
    from src.libs.db import models  # noqa: F401  # 注册全部 ORM metadata

    if async_engine is None:
        return
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def init_db_sync() -> None:
    """创建所有 ORM 表（同步），脚本场景使用"""
    from src.libs.db import models  # noqa: F401  # 注册全部 ORM metadata

    if sync_engine is None:
        return
    Base.metadata.create_all(bind=sync_engine)
