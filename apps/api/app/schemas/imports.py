"""SQLite 快照导入接口的请求/响应模型（TASK-006）。"""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ForeignKeyProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_column: str = Field(description="源表外键列名")
    target_table: str = Field(description="引用的目标表名")
    target_column: str = Field(description="引用的目标列名")


class TableProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="表名")
    row_count: int = Field(description="表行数")
    columns: list[str] = Field(description="按定义顺序排列的列名")
    foreign_keys: list[ForeignKeyProbe] = Field(default_factory=list, description="表外键列表")


class SchemaProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: str = Field(description="快照文件 SHA-256")
    size_bytes: int = Field(description="快照文件字节数")
    table_count: int = Field(description="数据表数量（不含 sqlite_ 系统表）")
    total_rows: int = Field(description="所有数据表行数之和")
    foreign_key_count: int = Field(description="外键定义总数")
    tables: list[TableProbe] = Field(default_factory=list, description="表结构探测明细")


class DanglingEdgeSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_external_xid: str | None = Field(default=None, description="悬空边自身的 external_xid（若有）")
    owner_external_xid: str | None = Field(default=None, description="owner 对象的 external_xid（可解析时）")
    def_external_xid: str | None = Field(default=None, description="def 对象的 external_xid（可解析时）")
    reason: Literal["null_owner", "missing_owner", "null_target", "missing_target"] = Field(
        description="悬空原因：owner 为空/缺失时边被丢弃；target 为空/缺失时保留边但 def_item_id 置空"
    )


class ImportSummary(BaseModel):
    """SQLite 快照导入统计摘要。"""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID = Field(description="本次导入任务 ID（import_jobs.id）")
    workspace_id: UUID = Field(description="新创建（或重复导入命中）的 workspace ID")
    workspace_name: str = Field(description="workspace 名称")
    filename: str | None = Field(default=None, description="上传的原始文件名")
    sha256: str = Field(description="快照文件 SHA-256（幂等判定依据）")
    source_type: Literal["sqlite"] = Field(description="数据源类型")
    idempotent: bool = Field(description="true 表示命中重复导入，未再次写入数据")
    idempotent_hint: str | None = Field(default=None, description="重复导入时的提示信息")
    table_counts: dict[str, int] = Field(description="各逻辑表实际导入行数")
    unmapped_columns: dict[str, list[str]] = Field(
        default_factory=dict, description="源表中未被 Adapter 映射的列（key 为源表名）"
    )
    unmapped_tables: list[str] = Field(
        default_factory=list, description="源库中未被 Adapter 映射的表"
    )
    dangling_edge_count: int = Field(description="悬空边数量")
    dangling_edge_samples: list[DanglingEdgeSample] = Field(
        default_factory=list, description="悬空边样例（最多 20 条）"
    )
    warnings: list[str] = Field(default_factory=list, description="导入告警信息")
    duration_ms: float = Field(description="导入耗时（毫秒）")
    probe: SchemaProbe = Field(description="源快照 Schema 探测结果")


class ExportConfigInfo(BaseModel):
    """XML ``<ExportConfig>`` 内容（值缺失时为 null）。"""

    model_config = ConfigDict(extra="forbid")

    include_plain_descriptions: bool | None = Field(default=None, description="IncludePlainDescriptionsValue")
    include_binary_descriptions: bool | None = Field(default=None, description="IncludeBinaryDescriptionsValue")
    include_parts: bool | None = Field(default=None, description="IncludePartsValue")
    include_meta_model: bool | None = Field(default=None, description="IncludeMetaModelValue")
    raw: dict[str, str] = Field(default_factory=dict, description="原样保留的 ExportConfig 键值")


class RvfBinaryItem(BaseModel):
    """仅含 ``<Binary>`` 而无可用 ``<Plain>`` 的 Item（RVF 二进制描述）。"""

    model_config = ConfigDict(extra="forbid")

    external_xid: str = Field(description="Item 的 external_xid")
    desc_raw_ref: str | None = Field(
        default=None, description="原始 base64 负载落盘引用（相对 DATA_DIR，如 rvf/<workspace_id>/<xid>.rvf.b64）"
    )
    payload_bytes: int = Field(description="原始 base64 负载文本的字节数")
    payload_sha256: str = Field(description="原始 base64 负载文本的 SHA-256")
    base64_valid: bool = Field(description="负载是否为合法 base64")


class XmlImportSummary(BaseModel):
    """ModelExchange XML 流式导入统计摘要（TASK-007）。"""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID = Field(description="本次导入任务 ID（import_jobs.id）")
    workspace_id: UUID = Field(description="新创建（或重复导入命中）的 workspace ID")
    workspace_name: str = Field(description="workspace 名称")
    filename: str | None = Field(default=None, description="上传的原始文件名")
    sha256: str = Field(description="XML 文件 SHA-256（幂等判定依据）")
    source_type: Literal["xml"] = Field(description="数据源类型")
    idempotent: bool = Field(description="true 表示命中重复导入，未再次写入数据")
    idempotent_hint: str | None = Field(default=None, description="重复导入时的提示信息")
    model_exchange_version: str | None = Field(default=None, description="<ModelExchange version>")
    generator: str | None = Field(default=None, description="<ModelExchange generator>")
    export_date: str | None = Field(default=None, description="<Info>/<ExportDate>")
    export_config: ExportConfigInfo = Field(description="<Info>/<ExportConfig>")
    table_counts: dict[str, int] = Field(description="各逻辑表实际导入行数")
    rvf_binary_count: int = Field(description="仅含 <Binary> 无可用 <Plain> 的 Item 数量")
    rvf_binary_items: list[RvfBinaryItem] = Field(
        default_factory=list, description="RVF 二进制描述 Item 明细（external_xid/落盘引用/校验）"
    )
    mixed_description_count: int = Field(default=0, description="同时含 <Plain> 与 <Binary> 的 Item 数量（以 Plain 为准）")
    libraries_auto_created: int = Field(default=0, description="按 Item 引用的 library key 自动创建的库数量")
    dangling_edge_count: int = Field(description="悬空边数量")
    dangling_edge_samples: list[DanglingEdgeSample] = Field(
        default_factory=list, description="悬空边样例（最多 20 条）"
    )
    warnings: list[str] = Field(default_factory=list, description="导入告警信息")
    duration_ms: float = Field(description="导入耗时（毫秒）")
