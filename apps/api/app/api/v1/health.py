"""健康检查接口：GET /api/v1/health。"""
from __future__ import annotations

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.db import check_database
from app.schemas.health import HealthResponse

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="健康检查",
    description="返回服务状态、数据库连通性、数据库方言与后端版本。",
)
async def health() -> HealthResponse:
    settings = get_settings()
    connected = await check_database()
    return HealthResponse(
        status="ok" if connected else "degraded",
        db_connected=connected,
        db_dialect=settings.db_dialect,
        version=settings.app_version,
    )
