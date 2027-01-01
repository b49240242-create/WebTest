"""v1 版本路由。

除健康检查与认证端点（/auth/*）外，所有业务接口均要求携带有效 JWT（TASK-018）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.v1 import (
    acls,
    auth,
    checks,
    editing,
    exports,
    health,
    import_jobs,
    items,
    meta,
    query,
    views,
    workspaces,
)
from app.core.security import get_current_user

api_router = APIRouter()

# 公开端点：健康检查 + 登录/当前用户
api_router.include_router(health.router, tags=["system"])
api_router.include_router(auth.router)

# 受保护端点：全部要求有效访问令牌
_require_auth = [Depends(get_current_user)]
for _router in (
    meta.global_router,
    meta.router,
    items.router,
    query.router,
    checks.router,
    import_jobs.router,
    workspaces.router,
    exports.router,
    views.router,
    editing.router,
    acls.router,
):
    api_router.include_router(_router, dependencies=_require_auth)

__all__ = ["api_router"]
