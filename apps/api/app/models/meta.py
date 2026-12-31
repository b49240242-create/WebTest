"""元层与系统表：workspaces、meta_*、role_mappings（TASK-004）。"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    ForeignKey,
    false,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    CreatedAtMixin,
    JSONType,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from app.models.enums import (
    AttributeDataType,
    BindingKind,
    SourceType,
    enum_type,
)


class Workspace(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """多项目 / 多快照隔离容器。"""

    __tablename__ = "workspaces"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[SourceType] = mapped_column(
        enum_type(SourceType, "workspace_source_type"),
        nullable=False,
        server_default=SourceType.NATIVE.value,
        default=SourceType.NATIVE,
    )
    schema_version: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default="1", default="1"
    )
    # 导入时的 ExportConfig / ExportDate / ExportedItem 等原始元数据
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)


class MetaObjType(UUIDPrimaryKeyMixin, Base):
    """基础对象类型（Part 可指向的 def_obj 类型）。"""

    __tablename__ = "meta_obj_types"
    __table_args__ = (
        UniqueConstraint("workspace_id", "sid", name="uq_meta_obj_types_workspace_sid"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_meta_obj_types_workspace"),
        nullable=False,
    )
    sid: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class MetaItemType(UUIDPrimaryKeyMixin, Base):
    """Item 类型定义（支持父类型层次）。"""

    __tablename__ = "meta_item_types"
    __table_args__ = (
        UniqueConstraint("workspace_id", "sid", name="uq_meta_item_types_workspace_sid"),
        ForeignKeyConstraint(
            ["workspace_id", "parent_sid"],
            ["meta_item_types.workspace_id", "meta_item_types.sid"],
            name="fk_meta_item_types_parent",
            ondelete="CASCADE",
        ),
        Index("ix_meta_item_types_workspace_parent", "workspace_id", "parent_sid"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_meta_item_types_workspace"),
        nullable=False,
    )
    sid: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    parent_sid: Mapped[str | None] = mapped_column(String(128), nullable=True)
    abstract: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), default=False)
    # 默认视图（view_configs.id）；为避免与 view_configs 形成循环外键，此处不加 DB 级 FK
    default_view_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    icon: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description_plain: Mapped[str | None] = mapped_column(Text, nullable=True)


class MetaPartType(UUIDPrimaryKeyMixin, Base):
    """关系边（Part）类型定义。"""

    __tablename__ = "meta_part_types"
    __table_args__ = (
        UniqueConstraint("workspace_id", "sid", name="uq_meta_part_types_workspace_sid"),
        ForeignKeyConstraint(
            ["workspace_id", "owner_item_type_sid"],
            ["meta_item_types.workspace_id", "meta_item_types.sid"],
            name="fk_meta_part_types_owner_item_type",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "def_obj_type_sid"],
            ["meta_obj_types.workspace_id", "meta_obj_types.sid"],
            name="fk_meta_part_types_def_obj_type",
            ondelete="RESTRICT",
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_meta_part_types_workspace"),
        nullable=False,
    )
    sid: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_item_type_sid: Mapped[str] = mapped_column(String(128), nullable=False)
    def_obj_type_sid: Mapped[str] = mapped_column(String(128), nullable=False)
    multiplicity: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="0..*", default="0..*"
    )
    is_reference: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )
    description_plain: Mapped[str | None] = mapped_column(Text, nullable=True)


class MetaAttributeType(UUIDPrimaryKeyMixin, Base):
    """属性定义（属性值的类型与校验约束来源）。"""

    __tablename__ = "meta_attribute_types"
    __table_args__ = (
        UniqueConstraint("workspace_id", "sid", name="uq_meta_attribute_types_workspace_sid"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_meta_attribute_types_workspace"),
        nullable=False,
    )
    sid: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    data_type: Mapped[AttributeDataType] = mapped_column(
        enum_type(AttributeDataType, "attribute_data_type"),
        nullable=False,
        server_default=AttributeDataType.STRING.value,
        default=AttributeDataType.STRING,
    )
    enum_values: Mapped[list[Any] | None] = mapped_column(JSONType, nullable=True)
    default_value: Mapped[Any | None] = mapped_column(JSONType, nullable=True)
    is_multivalue: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )
    unit: Mapped[str | None] = mapped_column(String(50), nullable=True)
    description_plain: Mapped[str | None] = mapped_column(Text, nullable=True)


class MetaTypeAttribute(UUIDPrimaryKeyMixin, Base):
    """类型-属性绑定关系（绑定到 ItemType 或 PartType）。"""

    __tablename__ = "meta_type_attributes"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "bind_type",
            "owner_type_sid",
            "attribute_type_sid",
            name="uq_meta_type_attributes_binding",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "attribute_type_sid"],
            ["meta_attribute_types.workspace_id", "meta_attribute_types.sid"],
            name="fk_meta_type_attributes_attribute_type",
            ondelete="CASCADE",
        ),
        Index("ix_meta_type_attributes_owner", "workspace_id", "bind_type", "owner_type_sid"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_meta_type_attributes_workspace"),
        nullable=False,
    )
    bind_type: Mapped[BindingKind] = mapped_column(
        enum_type(BindingKind, "binding_kind"), nullable=False
    )
    owner_type_sid: Mapped[str] = mapped_column(String(128), nullable=False)
    attribute_type_sid: Mapped[str] = mapped_column(String(128), nullable=False)
    is_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )
    sort_order: Mapped[int] = mapped_column(
        nullable=False, server_default=text("0"), default=0
    )


class RoleMapping(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """逻辑角色 → 当前 workspace 实际 SID 的可配置映射（roles.json 持久化）。"""

    __tablename__ = "role_mappings"
    __table_args__ = (
        UniqueConstraint("workspace_id", "logical_role", name="uq_role_mappings_workspace_role"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_role_mappings_workspace"),
        nullable=False,
    )
    logical_role: Mapped[str] = mapped_column(String(100), nullable=False)
    target_sid: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
