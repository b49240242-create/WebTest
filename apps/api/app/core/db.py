"""数据库连接：SQLAlchemy 2.0 异步引擎，兼容 SQLite 与 PostgreSQL。"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_engine_url: str | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def ensure_sqlite_dir(url: str) -> None:
    """SQLite 文件型 URL 的父目录不存在时自动创建。"""
    if not url.startswith("sqlite"):
        return
    path_part = url.split(":///", 1)
    if len(path_part) != 2:
        return
    file_path = path_part[1].split("?", 1)[0]
    if not file_path or file_path == ":memory:":
        return
    Path(file_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def get_async_engine() -> AsyncEngine:
    """惰性创建异步引擎；URL 变化时重建（便于测试与配置热切换）。"""
    global _engine, _engine_url, _session_factory
    settings = get_settings()
    url = settings.async_database_url
    if _engine is not None and _engine_url == url:
        return _engine

    ensure_sqlite_dir(url)
    kwargs: dict = {"pool_pre_ping": True}
    if settings.db_dialect == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False}

    if _engine is not None:
        # 旧引擎异步释放交给事件循环；此处仅解除引用
        _engine = None
    _engine = create_async_engine(url, **kwargs)
    _engine_url = url
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None or _engine is None:
        get_async_engine()
    assert _session_factory is not None
    return _session_factory


async def dispose_engine() -> None:
    """应用关闭时释放连接池。"""
    global _engine, _engine_url, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _engine_url = None
    _session_factory = None


async def check_database() -> bool:
    """执行 SELECT 1 探测数据库连通性；任何异常均视为不可用。"""
    engine = get_async_engine()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001 - 健康检查需要吞掉所有连接异常
        logger.warning("database health check failed: %s", exc)
        return False


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：每个请求一个 AsyncSession，请求结束自动关闭（TASK-008）。"""
    factory = get_session_factory()
    async with factory() as session:
        yield session
