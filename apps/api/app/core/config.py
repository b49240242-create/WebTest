"""应用配置：基于 pydantic-settings，从环境变量 / .env 加载。"""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "WebTest API"
    app_env: str = "development"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"

    # 默认使用本地 SQLite（aiosqlite 异步驱动）；PostgreSQL 见 .env.example
    database_url: str = "sqlite+aiosqlite:///./data/webtest.dev.db"
    data_dir: str = "./data"
    max_upload_mb: int = 512

    # 前端开发服务器地址（CORS 白名单）
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    @property
    def async_database_url(self) -> str:
        """返回适用于 SQLAlchemy AsyncEngine 的 URL。"""
        url = self.database_url
        if url.startswith("sqlite://"):
            return url.replace("sqlite://", "sqlite+aiosqlite://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        return url

    @property
    def sync_database_url(self) -> str:
        """返回适用于 SQLAlchemy 同步 Engine 的 URL（Alembic / 脚本使用）。"""
        url = self.async_database_url
        if url.startswith("sqlite+aiosqlite://"):
            return url.replace("sqlite+aiosqlite://", "sqlite://", 1)
        if url.startswith("postgresql+asyncpg://"):
            return url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
        return url

    @property
    def db_dialect(self) -> str:
        """数据库方言名：sqlite / postgresql / 其他。"""
        scheme = self.async_database_url.split("://", 1)[0]
        return scheme.split("+", 1)[0]


@lru_cache
def get_settings() -> Settings:
    return Settings()
