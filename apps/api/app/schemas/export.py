"""Grid 矩阵导出（Excel）与视图配置的请求/响应模型（TASK-015）。"""
from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# Grid 内置字段列白名单（key → 默认表头）
FIELD_COLUMNS: dict[str, str] = {
    "external_xid": "External ID",
    "item_type_sid": "Item Type",
    "name": "Name",
    "version_label": "Version",
    "version_num": "Version Num",
    "status": "Status",
    "is_latest": "Is Latest",
    "library_name": "Library",
    "desc_format": "Desc Format",
    "updated_at": "Updated At",
}

# 关联计数列白名单（key → 默认表头）
COUNT_COLUMNS: dict[str, str] = {
    "outgoing_total": "Outgoing Edges",
    "incoming_total": "Incoming Edges",
}

EXPORT_MAX_ROWS = 5000
VIEW_CONFIG_MAX_BYTES = 64 * 1024


class ExportColumnSpec(BaseModel):
    """单列定义：kind 决定取值来源，key 为字段名或属性 SID。"""

    kind: Literal["field", "attribute", "count"]
    key: str = Field(min_length=1, max_length=128)
    header: str | None = Field(default=None, max_length=200)

    model_config = {"extra": "forbid"}

    @property
    def resolved_header(self) -> str:
        if self.header:
            return self.header
        if self.kind == "field":
            return FIELD_COLUMNS.get(self.key, self.key)
        if self.kind == "count":
            return COUNT_COLUMNS.get(self.key, self.key)
        return self.key

    @field_validator("key")
    @classmethod
    def _validate_key(cls, key: str, info) -> str:  # noqa: ANN001
        kind = info.data.get("kind")
        if kind == "field" and key not in FIELD_COLUMNS:
            raise ValueError(
                f"Unknown field key {key!r}; allowed: {', '.join(FIELD_COLUMNS)}"
            )
        if kind == "count" and key not in COUNT_COLUMNS:
            raise ValueError(
                f"Unknown count key {key!r}; allowed: {', '.join(COUNT_COLUMNS)}"
            )
        return key


class ExcelExportRequest(BaseModel):
    """导出请求：行过滤条件 + 列配置。"""

    q: str | None = Field(default=None, max_length=200)
    item_type_sid: str | None = Field(default=None, max_length=128)
    status: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, max_length=200)
    columns: list[ExportColumnSpec] = Field(min_length=1, max_length=60)
    max_rows: int = Field(default=EXPORT_MAX_ROWS, ge=1, le=EXPORT_MAX_ROWS)

    model_config = {"extra": "forbid"}


class ViewConfigOut(BaseModel):
    id: str
    workspace_id: str
    name: str
    view_type: str
    config: dict[str, Any]
    is_shared: bool
    created_at: str | None = None
    updated_at: str | None = None


class ViewConfigCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    view_type: Literal["grid", "graph", "chart", "check"]
    config: dict[str, Any] = Field(default_factory=dict)
    is_shared: bool = False

    model_config = {"extra": "forbid"}


class ViewConfigListResponse(BaseModel):
    items: list[ViewConfigOut]
    total: int


def unix_ts() -> int:
    """导出文件名用的秒级时间戳。"""
    return int(time.time())
