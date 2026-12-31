"""身份与权限表：users、groups、group_members、library_acls（TASK-004 建表，TASK-018 启用）。"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from app.models.enums import Permission, PrincipalType, enum_type


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """本地用户（V1 本地 JWT 登录；V2 可对接 OIDC）。"""

    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true(), default=True
    )
    is_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )


class Group(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """用户组（workspace_id 为空表示全局组）。"""

    __tablename__ = "groups"
    __table_args__ = (Index("ix_groups_workspace", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_groups_workspace"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)


class GroupMember(Base):
    """组成员（联合主键）。"""

    __tablename__ = "group_members"
    __table_args__ = (Index("ix_group_members_user", "user_id"),)

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE", name="fk_group_members_group"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", name="fk_group_members_user"),
        primary_key=True,
    )


class LibraryAcl(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Library 级 ACL（支持按用户或用户组授权，二进制位由读/写/发布/管理四级枚举表达）。"""

    __tablename__ = "library_acls"
    __table_args__ = (
        UniqueConstraint(
            "library_id",
            "principal_type",
            "principal_id",
            name="uq_library_acls_principal",
        ),
        Index("ix_library_acls_principal", "principal_type", "principal_id"),
    )

    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("libraries.id", ondelete="CASCADE", name="fk_library_acls_library"),
        nullable=False,
    )
    principal_type: Mapped[PrincipalType] = mapped_column(
        enum_type(PrincipalType, "principal_type"), nullable=False
    )
    principal_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    permission: Mapped[Permission] = mapped_column(
        enum_type(Permission, "acl_permission"), nullable=False
    )
