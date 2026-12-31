"""元模型字典、统计与角色映射的请求/响应模型（TASK-008）。

前端只依赖这些接口即可动态获知全部 ItemType / PartType / AttributeType、
枚举值与角色映射，不需要硬编码任何业务 SID。
"""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AttributeSummary(BaseModel):
    """AttributeType 的核心字段（用在属性字典与绑定展开中）。"""

    model_config = ConfigDict(extra="forbid")

    sid: str = Field(description="属性类型 SID")
    name: str = Field(description="属性显示名")
    data_type: str = Field(description="数据类型：string/int/float/bool/enum/date/text/xml")
    enum_values: list[Any] | None = Field(default=None, description="枚举可选值（仅 enum 类型有值）")
    default_value: Any | None = Field(default=None, description="默认值")
    is_multivalue: bool = Field(description="是否多值属性")
    unit: str | None = Field(default=None, description="单位")
    description_plain: str | None = Field(default=None, description="属性说明")


class BoundAttributeOut(AttributeSummary):
    """绑定到具体 ItemType / PartType 的属性（含绑定元数据）。"""

    is_required: bool = Field(description="是否必填")
    is_primary: bool = Field(description="是否主属性（标题/标识展示用）")
    sort_order: int = Field(description="表单中的排序权重（越小越靠前）")


class AttributeBindingRef(BaseModel):
    """AttributeType 被哪些类型绑定引用。"""

    model_config = ConfigDict(extra="forbid")

    bind_type: Literal["item", "part"] = Field(description="绑定目标种类：item=ItemType，part=PartType")
    owner_type_sid: str = Field(description="绑定到的 ItemType / PartType SID")


class AttributeTypeOut(AttributeSummary):
    """属性类型字典项（含反向绑定引用）。"""

    bound_to: list[AttributeBindingRef] = Field(
        default_factory=list, description="绑定了该属性的类型列表"
    )


class ItemTypeOut(BaseModel):
    """ItemType 字典项（含其绑定的属性定义）。"""

    model_config = ConfigDict(extra="forbid")

    sid: str = Field(description="ItemType SID")
    name: str = Field(description="显示名")
    parent_sid: str | None = Field(default=None, description="父类型 SID")
    abstract: bool = Field(description="是否抽象类型")
    default_view_id: UUID | None = Field(default=None, description="默认视图配置 ID")
    icon: str | None = Field(default=None, description="图标标识")
    description_plain: str | None = Field(default=None, description="类型说明")
    attributes: list[BoundAttributeOut] = Field(
        default_factory=list, description="该 ItemType 绑定的属性（按 sort_order 排序）"
    )


class PartTypeOut(BaseModel):
    """PartType（关系边类型）字典项。"""

    model_config = ConfigDict(extra="forbid")

    sid: str = Field(description="PartType SID")
    name: str = Field(description="显示名（如 derivesSafetyGoal）")
    owner_item_type_sid: str = Field(description="边的 owner 端 ItemType SID")
    owner_item_type_name: str | None = Field(default=None, description="owner 端 ItemType 名称")
    def_obj_type_sid: str = Field(description="边的 def 端对象类型 SID")
    def_obj_type_name: str | None = Field(default=None, description="def 端对象类型名称")
    multiplicity: str = Field(description="重数，如 1..* / 0..1")
    is_reference: bool = Field(description="是否引用型边")
    description_plain: str | None = Field(default=None, description="边类型说明")
    attributes: list[BoundAttributeOut] = Field(
        default_factory=list, description="该 PartType 绑定的属性"
    )


class ObjTypeOut(BaseModel):
    """基础对象类型字典项。"""

    model_config = ConfigDict(extra="forbid")

    sid: str = Field(description="ObjType SID")
    name: str = Field(description="显示名")
    description: str | None = Field(default=None, description="说明")


class EnumValuesOut(BaseModel):
    """领域枚举字典（值均为落库使用的字符串）。"""

    model_config = ConfigDict(extra="forbid")

    source_type: list[str] = Field(description="workspace 来源类型")
    binding_kind: list[str] = Field(description="属性绑定目标种类")
    attribute_data_type: list[str] = Field(description="属性数据类型")
    version_status: list[str] = Field(description="Item 版本状态")
    desc_format: list[str] = Field(description="描述格式（rvf_binary 表示仅二进制 RVF 描述）")
    issue_status: list[str] = Field(description="问题单状态")
    severity: list[str] = Field(description="一致性检查严重度")
    view_type: list[str] = Field(description="视图类型")
    run_status: list[str] = Field(description="一致性检查运行状态")
    principal_type: list[str] = Field(description="ACL 主体类型")
    permission: list[str] = Field(description="ACL 权限")
    import_job_status: list[str] = Field(description="导入任务状态")


class ItemTypeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ItemTypeOut] = Field(description="ItemType 列表（按 sid 排序）")
    total: int = Field(description="返回条数")


class PartTypeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PartTypeOut] = Field(description="PartType 列表（按 sid 排序）")
    total: int = Field(description="返回条数")


class AttributeTypeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AttributeTypeOut] = Field(description="AttributeType 列表（按 sid 排序）")
    total: int = Field(description="返回条数")


class ObjTypeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ObjTypeOut] = Field(description="ObjType 列表（按 sid 排序）")
    total: int = Field(description="返回条数")


class TypeCount(BaseModel):
    """按类型分组的数量（用于概览与元模型统计）。"""

    model_config = ConfigDict(extra="forbid")

    sid: str = Field(description="类型 SID")
    name: str | None = Field(default=None, description="类型名称")
    count: int = Field(description="数量")


class MetaCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    obj_types: int = Field(description="ObjType 数量")
    item_types: int = Field(description="ItemType 数量")
    part_types: int = Field(description="PartType 数量")
    attribute_types: int = Field(description="AttributeType 数量")
    type_attributes: int = Field(description="类型-属性绑定数量")
    role_mappings: int = Field(description="角色映射数量")


class DataCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    libraries: int = Field(description="Library 数量")
    items: int = Field(description="Item 数量（全部版本）")
    parts: int = Field(description="Part 数量")


class DescFormatCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    none: int = Field(description="无描述")
    plain: int = Field(description="纯文本描述")
    html: int = Field(description="HTML 描述")
    rvf_binary: int = Field(description="仅二进制 RVF 描述（desc_plain 为空）")


class MetaSummaryOut(BaseModel):
    """元模型与数据规模统计。"""

    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID = Field(description="workspace ID")
    workspace_name: str = Field(description="workspace 名称")
    source_type: str = Field(description="workspace 来源类型")
    meta_counts: MetaCounts = Field(description="元模型定义数量")
    data_counts: DataCounts = Field(description="实例数据数量")
    desc_format_counts: DescFormatCounts = Field(description="Item 描述格式分布")
    items_by_type: list[TypeCount] = Field(description="按 ItemType 分布的 Item 数量（含 0 项）")
    parts_by_type: list[TypeCount] = Field(description="按 PartType 分布的 Part 数量（含 0 项）")


class RoleMappingOut(BaseModel):
    """单条角色映射及其目标解析结果。"""

    model_config = ConfigDict(extra="forbid")

    logical_role: str = Field(description="逻辑角色名（如 SafetyGoal / HARA_Event / SOA_Service）")
    target_sid: str = Field(description="映射到的实际 SID")
    description: str | None = Field(default=None, description="角色说明")
    target_exists: bool = Field(description="target_sid 是否存在于当前 workspace 的元模型中")
    target_kind: Literal["item_type", "part_type", "obj_type"] | None = Field(
        default=None, description="命中的元模型种类（item_type 优先于 part_type，再于 obj_type）"
    )
    target_name: str | None = Field(default=None, description="命中目标的显示名")


class RoleMappingProfileOut(BaseModel):
    """当前 workspace 的角色映射配置文件（与 roles.json 同构）。"""

    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID = Field(description="workspace ID")
    profile: str | None = Field(default=None, description="配置档名称（roles.json 的 profile）")
    description: str | None = Field(default=None, description="配置说明")
    roles: list[RoleMappingOut] = Field(description="角色映射条目（按 logical_role 排序）")
    warnings: list[str] = Field(
        default_factory=list, description="target_sid 在元模型中不存在的告警"
    )


class RoleMappingEntryIn(BaseModel):
    """roles.json 中的单条角色映射。"""

    model_config = ConfigDict(extra="forbid")

    logical_role: str = Field(min_length=1, max_length=100, description="逻辑角色名")
    target_sid: str = Field(min_length=1, max_length=128, description="目标 SID")
    description: str | None = Field(default=None, max_length=2000, description="角色说明")

    @field_validator("logical_role", "target_sid")
    @classmethod
    def _strip_and_reject_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped


class RoleMappingUpdateRequest(BaseModel):
    """PUT /meta/role-mappings 的请求体（与 roles.json 文件内容同构）。"""

    model_config = ConfigDict(extra="forbid")

    profile: str | None = Field(default=None, max_length=200, description="配置档名称")
    description: str | None = Field(default=None, max_length=2000, description="配置说明")
    roles: list[RoleMappingEntryIn] = Field(max_length=500, description="全量角色映射条目")


class MetaDictionaryOut(BaseModel):
    """一次返回前端渲染所需的全部元模型定义与枚举值。"""

    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID = Field(description="workspace ID")
    item_types: list[ItemTypeOut] = Field(description="ItemType 及其绑定属性")
    part_types: list[PartTypeOut] = Field(description="PartType 及其绑定属性")
    attribute_types: list[AttributeTypeOut] = Field(description="AttributeType 字典")
    obj_types: list[ObjTypeOut] = Field(description="ObjType 字典")
    role_mappings: RoleMappingProfileOut = Field(description="角色映射配置")
    enums: EnumValuesOut = Field(description="领域枚举字典")
