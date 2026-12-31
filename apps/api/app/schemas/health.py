"""健康检查响应模型。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = Field(description="ok=数据库连通；degraded=服务在线但数据库不可用")
    db_connected: bool = Field(description="数据库是否连通")
    db_dialect: str = Field(description="数据库方言：sqlite / postgresql")
    version: str = Field(description="后端版本号")
