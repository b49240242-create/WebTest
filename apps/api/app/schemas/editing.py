"""版本化编辑与审计的请求/响应模型（TASK-018）。"""
from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ItemCreateRequest(BaseModel):
    """创建草稿对象。"""

    model_config = ConfigDict(extra="forbid")

    item_type_sid: str = Field(min_length=1, max_length=128)
    name: str = Field(default="", max_length=300)
    external_xid: str | None = Field(default=None, max_length=128)
    library_id: uuid.UUID | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class ItemPatchRequest(BaseModel):
    """原地修改（仅未冻结草稿允许；已发布节点返回 409 + next_action）。"""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=300)
    attributes: dict[str, Any] | None = Field(
        default=None, description="浅合并到现有 attributes；值传 null 表示删除该属性键"
    )
    reason: str | None = Field(default=None, max_length=2000)


class ReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=2000)


class ItemWriteOut(BaseModel):
    """写操作返回的条目精简表示。"""

    id: str
    workspace_id: str
    external_xid: str
    lineage_id: str
    item_type_sid: str
    name: str
    version_label: str
    version_num: int
    is_latest: bool
    status: str
    is_frozen: bool
    library_id: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    updated_at: str | None = None


class AuditLogOut(BaseModel):
    id: str
    action: str
    object_type: str
    object_id: str | None = None
    object_external_xid: str | None = None
    actor_user_id: str | None = None
    actor_username: str | None = None
    before_json: dict[str, Any] | None = None
    after_json: dict[str, Any] | None = None
    reason: str | None = None
    created_at: str | None = None


class ItemHistoryOut(BaseModel):
    """版本历史（同 lineage 全部版本）+ 审计日志（含 JSON Diff）。"""

    item_id: str
    lineage_id: str
    versions: list[ItemWriteOut]
    audit_logs: list[AuditLogOut]


class AuditLogListOut(BaseModel):
    items: list[AuditLogOut]
    total: int
    limit: int
    offset: int
    has_more: bool


class PartCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_item_id: uuid.UUID
    def_item_id: uuid.UUID
    part_type_sid: str = Field(min_length=1, max_length=128)
    external_xid: str | None = Field(default=None, max_length=128)
    part_name: str | None = Field(default=None, max_length=300)
    attributes: dict[str, Any] = Field(default_factory=dict)


class PartPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_name: str | None = Field(default=None, max_length=300)
    attributes: dict[str, Any] | None = Field(default=None, description="浅合并；null 值删除键")
    reason: str | None = Field(default=None, max_length=2000)


class PartWriteOut(BaseModel):
    id: str
    workspace_id: str
    external_xid: str | None = None
    part_type_sid: str
    owner_item_id: str
    def_item_id: str | None = None
    part_name: str | None = None
    sort_order: int
    attributes: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
