"""实例与版本表：libraries、items、parts（TASK-004）。"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    CreatedAtMixin,
    JSONType,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from app.models.enums import DescFormat, VersionStatus, enum_type


class Library(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """权限与归属容器（支持父子继承 ACL）。"""

    __tablename__ = "libraries"
    __table_args__ = (Index("ix_libraries_workspace_parent", "workspace_id", "parent_id"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_libraries_workspace"),
        nullable=False,
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("libraries.id", ondelete="CASCADE", name="fk_libraries_parent"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    inherit_acl: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true(), default=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class Item(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """逻辑对象与版本化节点。"""

    __tablename__ = "items"
    __table_args__ = (
        UniqueConstraint("workspace_id", "external_xid", name="uq_items_workspace_external_xid"),
        UniqueConstraint("lineage_id", "version_num", name="uq_items_lineage_version"),
        ForeignKeyConstraint(
            ["workspace_id", "item_type_sid"],
            ["meta_item_types.workspace_id", "meta_item_types.sid"],
            name="fk_items_item_type",
            ondelete="RESTRICT",
        ),
        # 同一 lineage 只允许一个 is_latest 版本（SQLite 与 PostgreSQL 各自的部分唯一索引条件）
        Index(
            "uq_items_lineage_latest",
            "lineage_id",
            unique=True,
            sqlite_where=text("is_latest = 1"),
            postgresql_where=text("is_latest"),
        ),
        Index("ix_items_workspace_item_type", "workspace_id", "item_type_sid"),
        Index("ix_items_workspace_lineage", "workspace_id", "lineage_id"),
        Index("ix_items_workspace_name", "workspace_id", "name"),
        Index("ix_items_workspace_latest", "workspace_id", "is_latest"),
        # PostgreSQL：属性 JSONB 的 GIN 索引（SQLite 上退化为普通索引，见迁移脚本说明）
        Index(
            "ix_items_attributes_gin",
            "attributes",
            postgresql_using="gin",
            postgresql_ops={"attributes": "jsonb_path_ops"},
        ).ddl_if(dialect="postgresql"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_items_workspace"),
        nullable=False,
    )
    external_xid: Mapped[str] = mapped_column(String(128), nullable=False)
    lineage_id: Mapped[uuid.UUID] = mapped_column(
        nullable=False, default=uuid.uuid4, index=False
    )
    item_type_sid: Mapped[str] = mapped_column(String(128), nullable=False)
    library_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("libraries.id", ondelete="SET NULL", name="fk_items_library"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False, server_default="", default="")
    version_label: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="1", default="1"
    )
    version_num: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1", default=1
    )
    is_latest: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true(), default=True
    )
    status: Mapped[VersionStatus] = mapped_column(
        enum_type(VersionStatus, "item_version_status"),
        nullable=False,
        server_default=VersionStatus.IN_WORK.value,
        default=VersionStatus.IN_WORK,
    )
    is_frozen: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )
    # 以 attribute_sid 为 key 的强类型属性值集合
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, server_default=text("'{}'"), default=dict
    )
    desc_format: Mapped[DescFormat] = mapped_column(
        enum_type(DescFormat, "item_desc_format"),
        nullable=False,
        server_default=DescFormat.NONE.value,
        default=DescFormat.NONE,
    )
    desc_plain: Mapped[str | None] = mapped_column(Text, nullable=True)
    desc_raw_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_items_owner_user"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_items_created_by"),
        nullable=True,
    )


class Part(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """有向带属性关系边（owner_item → def_item）。"""

    __tablename__ = "parts"
    __table_args__ = (
        UniqueConstraint("workspace_id", "external_xid", name="uq_parts_workspace_external_xid"),
        ForeignKeyConstraint(
            ["workspace_id", "part_type_sid"],
            ["meta_part_types.workspace_id", "meta_part_types.sid"],
            name="fk_parts_part_type",
            ondelete="RESTRICT",
        ),
        # 下行展开：owner 的某类关系
        Index("ix_parts_owner_out", "workspace_id", "owner_item_id", "part_type_sid"),
        # 上行反查：Where Used
        Index("ix_parts_def_in", "workspace_id", "def_item_id", "part_type_sid"),
        Index("ix_parts_workspace_type", "workspace_id", "part_type_sid"),
        Index(
            "ix_parts_attributes_gin",
            "attributes",
            postgresql_using="gin",
            postgresql_ops={"attributes": "jsonb_path_ops"},
        ).ddl_if(dialect="postgresql"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_parts_workspace"),
        nullable=False,
    )
    external_xid: Mapped[str | None] = mapped_column(String(128), nullable=True)
    part_type_sid: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE", name="fk_parts_owner_item"),
        nullable=False,
    )
    # 可空：导入快照中目标对象缺失（悬空边）时置空，由一致性检查规则报出
    def_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("items.id", ondelete="SET NULL", name="fk_parts_def_item"),
        nullable=True,
    )
    part_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, server_default=text("'{}'"), default=dict
    )
