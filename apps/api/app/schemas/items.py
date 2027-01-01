"""Item 查询相关响应模型（TASK-009）。"""
from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ItemSummary(BaseModel):
    """条目摘要（列表/搜索/子节点/反向引用共用）。"""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    external_xid: str
    item_type_sid: str
    name: str
    version_label: str
    version_num: int
    is_latest: bool
    status: str
    desc_format: str
    library_name: str | None = None
    # Grid 矩阵扩展列（include_counts=true 时返回；列表/子节点场景为 null）
    attributes: dict[str, str] | None = None
    outgoing_total: int | None = None
    incoming_total: int | None = None


class ItemSearchOut(BaseModel):
    """模糊搜索 / 列表响应。"""

    model_config = ConfigDict(extra="forbid")

    items: list[ItemSummary]
    total: int
    limit: int
    offset: int
    has_more: bool


class EdgePartInfo(BaseModel):
    """关系边（Part）概要。"""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    external_xid: str | None
    part_type_sid: str
    part_name: str | None
    sort_order: int


class ChildGroup(BaseModel):
    """按 PartType 分组的下行子节点组。"""

    model_config = ConfigDict(extra="forbid")

    part_type_sid: str
    part_type_name: str
    total: int
    limit: int
    offset: int
    has_more: bool
    edges: list["EdgeChildPair"]


class EdgeChildPair(BaseModel):
    """一条出边：Part 信息 + 子节点摘要。"""

    model_config = ConfigDict(extra="forbid")

    part: EdgePartInfo
    child: ItemSummary


class ChildrenOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    groups: list[ChildGroup]
    total_edges: int


class EdgeOwnerPair(BaseModel):
    """一条入边：Part 信息 + 所属节点摘要。"""

    model_config = ConfigDict(extra="forbid")

    part: EdgePartInfo
    owner: ItemSummary


class ReferencesOut(BaseModel):
    """上行反向引用（Where Used）响应。"""

    model_config = ConfigDict(extra="forbid")

    references: list[EdgeOwnerPair]
    total: int
    limit: int
    offset: int
    has_more: bool


class BoundAttributeDef(BaseModel):
    """绑定到该 Item 类型的属性定义。"""

    model_config = ConfigDict(extra="forbid")

    attribute_type_sid: str
    name: str
    data_type: str
    is_required: bool
    is_primary: bool
    sort_order: int
    enum_values: list[Any] | None = None
    unit: str | None = None


class EdgeTypeCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_type_sid: str
    part_type_name: str
    count: int


class ItemDetailOut(BaseModel):
    """单对象详情。"""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    external_xid: str
    lineage_id: uuid.UUID
    item_type_sid: str
    item_type_name: str | None = None
    name: str
    version_label: str
    version_num: int
    is_latest: bool
    status: str
    is_frozen: bool
    library_id: uuid.UUID | None = None
    library_name: str | None = None
    attributes: dict[str, Any]
    attribute_definitions: list[BoundAttributeDef]
    desc_format: str
    desc_plain: str | None
    desc_raw_ref: str | None
    created_at: str | None = None
    updated_at: str | None = None
    outgoing_counts: list[EdgeTypeCount]
    incoming_counts: list[EdgeTypeCount]
    outgoing_total: int
    incoming_total: int
