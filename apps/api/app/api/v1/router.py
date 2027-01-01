"""v1 版本路由。"""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import checks, exports, health, import_jobs, items, meta, query, views, workspaces

api_router = APIRouter()
api_router.include_router(health.router, tags=["system"])
api_router.include_router(meta.global_router)
api_router.include_router(meta.router)
api_router.include_router(items.router)
api_router.include_router(query.router)
api_router.include_router(checks.router)
api_router.include_router(import_jobs.router)
api_router.include_router(exports.router)
api_router.include_router(views.router)
api_router.include_router(workspaces.router)

__all__ = ["api_router"]
