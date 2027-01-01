"""多跳追溯与路径查询请求/响应模型（TASK-010）。"""
from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field


class EdgeSidFilter(BaseModel):
    """PartType 白名单/黑名单（同时给出时取交集）。"""

    model_config = ConfigDict(extra="forbid")

    include: list[str] | None = Field(default=None, description="白名单：仅沿这些 PartType 展开")
    exclude: list[str] | None = Field(default=None, description="黑名单：跳过这些 PartType")


class TraceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    start_item_id: uuid.UUID
    direction: str = Field(default="out", description="展开方向：out / in / both")
    edge_sids: EdgeSidFilter = Field(default_factory=EdgeSidFilter)
    max_depth: int = Field(default=6, ge=1, le=12, description="最大跳数（1..12，默认 6）")
    max_nodes: int = Field(default=500, ge=1, le=5000, description="返回节点上限（默认 500）")


class PathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    start_item_id: uuid.UUID
    target_item_id: uuid.UUID
    direction: str = Field(default="both", description="展开方向：out / in / both")
    edge_sids: EdgeSidFilter = Field(default_factory=EdgeSidFilter)
    max_depth: int = Field(default=6, ge=1, le=12)
    max_nodes: int = Field(default=500, ge=1, le=5000, description="搜索过程中访问节点上限")


class TraceNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    external_xid: str
    item_type_sid: str
    name: str
    status: str
    depth: int


class TraceEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_id: uuid.UUID
    part_type_sid: str
    owner_item_id: uuid.UUID | None
    def_item_id: uuid.UUID | None
    external_xid: str | None
    part_name: str | None


class TraceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[TraceNode]
    edges: list[TraceEdge]
    truncated: bool
    warnings: list[str]


class PathResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    found: bool
    nodes: list[TraceNode]  # 按起点→终点顺序
    edges: list[TraceEdge]  # 与 nodes 对齐的第 i 条边连接 nodes[i] → nodes[i+1]
    truncated: bool
    warnings: list[str]
