"""v1 版本路由。"""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import health, workspaces

api_router = APIRouter()
api_router.include_router(health.router, tags=["system"])
api_router.include_router(workspaces.router)

__all__ = ["api_router"]
