"""Alembic 环境：默认读应用 Settings（DATABASE_URL），同步驱动执行迁移。"""
from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# 允许 `alembic` 在 apps/api 目录下直接找到 app 包
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.config import get_settings  # noqa: E402
from app.models import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _resolve_url() -> str:
    """优先使用显式配置/测试注入的 URL，否则用应用 Settings 的同步 URL。"""
    injected = config.attributes.get("sqlalchemy_url")
    if injected:
        return str(injected)
    configured = config.get_main_option("sqlalchemy.url")
    if configured:
        return configured
    return get_settings().sync_database_url


def _ensure_sqlite_dir(url: str) -> None:
    if not url.startswith("sqlite"):
        return
    parts = url.split(":///", 1)
    if len(parts) != 2:
        return
    db_path = parts[1].split("?", 1)[0]
    if db_path and db_path != ":memory:":
        Path(db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL（用于检查 PostgreSQL DDL，不连接数据库）。"""
    url = _resolve_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _resolve_url()
    _ensure_sqlite_dir(url)
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = url
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_as_batch=url.startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
