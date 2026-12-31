"""Workspace 列表 / 详情 / 删除接口的响应模型（TASK-008）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.meta import DescFormatCounts, TypeCount


class WorkspaceCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: int = Field(description="Item 数量（全部版本）")
    parts: int = Field(description="Part 数量")
    libraries: int = Field(description="Library 数量")
    item_types: int = Field(description="ItemType 数量")
    part_types: int = Field(description="PartType 数量")
    attribute_types: int = Field(description="AttributeType 数量")
    role_mappings: int = Field(description="角色映射数量")
    import_jobs: int = Field(description="导入任务记录数（含失败与幂等命中）")


class WorkspaceSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(description="workspace ID")
    name: str = Field(description="workspace 名称")
    source_type: str = Field(description="来源类型：sqlite / xml / native")
    schema_version: str = Field(description="源快照 schema 版本")
    created_at: datetime = Field(description="创建时间")
    counts: WorkspaceCounts = Field(description="各表对象数量")


class WorkspaceListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[WorkspaceSummary] = Field(description="workspace 列表")
    total: int = Field(description="满足条件的 workspace 总数")
    limit: int = Field(description="本页大小")
    offset: int = Field(description="本页起始偏移")


class WorkspaceDetail(WorkspaceSummary):
    """workspace 详情：含导入元数据与分布统计。"""

    metadata_json: dict[str, Any] = Field(
        default_factory=dict, description="导入时保留的原始元数据（ExportConfig/ExportDate 等）"
    )
    items_by_type: list[TypeCount] = Field(description="按 ItemType 分布的 Item 数量（含 0 项）")
    parts_by_type: list[TypeCount] = Field(description="按 PartType 分布的 Part 数量（含 0 项）")
    desc_format_counts: DescFormatCounts = Field(description="Item 描述格式分布")


class WorkspaceDeleteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID = Field(description="被删除的 workspace ID")
    deleted: bool = Field(description="是否删除成功")
    deleted_rows: dict[str, int] = Field(description="各表实际删除的行数")
    rvf_files_removed: int = Field(description="清理的 RVF 落盘文件数")
