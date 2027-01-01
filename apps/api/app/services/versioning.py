"""版本化编辑、Library ACL 判定与审计日志（TASK-018）。

规则：
- 权限层级 read < write < release < admin；管理员全局绕过 ACL；
- 无 Library 归属（library_id 为空）的对象视为工作区级对象：登录即可写；
- 有 Library 归属的对象必须有对应的 library_acls 授权（用户直授或经用户组继承），否则 403；
- 已发布（is_frozen=True）对象禁止原地修改：409 + details.next_action = "create_new_version"；
- 所有写操作写一条 audit_logs（before/after 快照，前端据此展示 JSON Diff）。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models import (
    AuditLog,
    GroupMember,
    Item,
    Library,
    LibraryAcl,
    MetaItemType,
    MetaPartType,
    Part,
    User,
)
from app.models.enums import Permission, PrincipalType, VersionStatus

PERMISSION_RANK: dict[Permission, int] = {
    Permission.READ: 1,
    Permission.WRITE: 2,
    Permission.RELEASE: 3,
    Permission.ADMIN: 4,
}


# ---------------------------------------------------------------------------
# ACL 判定
# ---------------------------------------------------------------------------


async def effective_permission(session: AsyncSession, user: User, library_id: uuid.UUID | None) -> Permission | None:
    """计算用户对某 Library 的最高有效权限（管理员返回 admin；无授权返回 None）。"""
    if bool(user.is_admin):
        return Permission.ADMIN
    if library_id is None:
        # 工作区级对象（无 Library 归属）：登录用户视为具备写权限
        return Permission.WRITE

    group_ids = list(
        (
            await session.execute(
                select(GroupMember.group_id).where(GroupMember.user_id == user.id)
            )
        ).scalars()
    )

    # 注意：or_ 只能包裹“主体匹配”条件，library_id 必须是与条件（不能一起 OR）
    principal_conditions = [
        (LibraryAcl.principal_type == PrincipalType.USER) & (LibraryAcl.principal_id == user.id)
    ]
    if group_ids:
        principal_conditions.append(
            (LibraryAcl.principal_type == PrincipalType.GROUP) & (LibraryAcl.principal_id.in_(group_ids))
        )

    rows = list(
        (
            await session.execute(
                select(LibraryAcl.permission).where(
                    LibraryAcl.library_id == library_id, or_(*principal_conditions)
                )
            )
        ).scalars()
    )
    if not rows:
        return None
    best = max(rows, key=lambda p: PERMISSION_RANK.get(p if isinstance(p, Permission) else Permission(p), 0))
    return best if isinstance(best, Permission) else Permission(best)


async def ensure_library_permission(
    session: AsyncSession, user: User, library_id: uuid.UUID | None, required: Permission
) -> None:
    """校验用户对 Library 的权限，不足抛 403 forbidden。"""
    granted = await effective_permission(session, user, library_id)
    if granted is None or PERMISSION_RANK[granted] < PERMISSION_RANK[required]:
        raise AppError(
            "forbidden",
            f"缺少 {required.value} 权限（Library 级 ACL 未授权）。",
            403,
            details={
                "required": required.value,
                "granted": granted.value if granted else None,
                "library_id": str(library_id) if library_id else None,
            },
        )


# ---------------------------------------------------------------------------
# 审计
# ---------------------------------------------------------------------------


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def item_snapshot(item: Item) -> dict[str, Any]:
    return {
        "name": item.name,
        "status": item.status.value if isinstance(item.status, VersionStatus) else str(item.status),
        "version_label": item.version_label,
        "version_num": int(item.version_num),
        "is_latest": bool(item.is_latest),
        "is_frozen": bool(item.is_frozen),
        "attributes": dict(item.attributes or {}),
    }


def part_snapshot(part: Part) -> dict[str, Any]:
    return {
        "part_name": part.part_name,
        "part_type_sid": part.part_type_sid,
        "owner_item_id": str(part.owner_item_id),
        "def_item_id": str(part.def_item_id) if part.def_item_id else None,
        "attributes": dict(part.attributes or {}),
    }


async def log_audit(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    actor: User | None,
    action: str,
    object_type: str,
    object_id: uuid.UUID | None,
    object_external_xid: str | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        workspace_id=workspace_id,
        actor_user_id=actor.id if actor else None,
        action=action,
        object_type=object_type,
        object_id=object_id,
        object_external_xid=object_external_xid,
        before_json=before,
        after_json=after,
        reason=reason,
    )
    session.add(entry)
    return entry


def apply_attribute_patch(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """浅合并：patch 中值为 None 表示删除该键，其余覆盖。"""
    merged = dict(current or {})
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


# ---------------------------------------------------------------------------
# 冻结与 409
# ---------------------------------------------------------------------------


def _frozen_error(item: Item, *, action_hint: str = "修改") -> AppError:
    return AppError(
        "item_frozen",
        f"对象 {item.external_xid}（{item.version_label}）已发布冻结，禁止原地{action_hint}；请创建新版本后编辑。",
        409,
        details={
            "next_action": "create_new_version",
            "item_id": str(item.id),
            "external_xid": item.external_xid,
            "version_label": item.version_label,
            "version_num": int(item.version_num),
            "status": item.status.value if isinstance(item.status, VersionStatus) else str(item.status),
        },
    )


def ensure_item_mutable(item: Item, *, action_hint: str = "修改") -> None:
    status = item.status.value if isinstance(item.status, VersionStatus) else str(item.status)
    if bool(item.is_frozen) or status == VersionStatus.RELEASED.value:
        raise _frozen_error(item, action_hint=action_hint)


async def _get_item(session: AsyncSession, workspace_id: uuid.UUID, item_id: uuid.UUID) -> Item:
    item = await session.get(Item, item_id)
    if item is None or item.workspace_id != workspace_id:
        raise AppError(
            "item_not_found",
            f"Item {item_id} was not found in workspace {workspace_id}.",
            404,
            details={"item_id": str(item_id), "workspace_id": str(workspace_id)},
        )
    return item


async def _get_part(session: AsyncSession, workspace_id: uuid.UUID, part_id: uuid.UUID) -> Part:
    part = await session.get(Part, part_id)
    if part is None or part.workspace_id != workspace_id:
        raise AppError(
            "part_not_found",
            f"Part {part_id} was not found in workspace {workspace_id}.",
            404,
            details={"part_id": str(part_id), "workspace_id": str(workspace_id)},
        )
    return part


# ---------------------------------------------------------------------------
# 对象写操作
# ---------------------------------------------------------------------------


async def create_draft_item(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    item_type_sid: str,
    name: str,
    external_xid: str | None,
    library_id: uuid.UUID | None,
    attributes: dict[str, Any],
    actor: User,
) -> Item:
    type_exists = await session.scalar(
        select(func.count())
        .select_from(MetaItemType)
        .where(MetaItemType.workspace_id == workspace_id, MetaItemType.sid == item_type_sid)
    )
    if not type_exists:
        raise AppError(
            "unknown_item_type_sid",
            f"ItemType {item_type_sid!r} does not exist in this workspace's meta model.",
            400,
            details={"item_type_sid": item_type_sid},
        )

    if library_id is not None:
        library = await session.get(Library, library_id)
        if library is None or library.workspace_id != workspace_id:
            raise AppError(
                "library_not_found",
                f"Library {library_id} was not found in workspace {workspace_id}.",
                404,
                details={"library_id": str(library_id)},
            )
        await ensure_library_permission(session, actor, library_id, Permission.WRITE)
    else:
        await ensure_library_permission(session, actor, None, Permission.WRITE)

    xid = (external_xid or "").strip() or f"{item_type_sid.lower()}-draft-{uuid.uuid4().hex[:8]}"
    duplicate = await session.scalar(
        select(func.count())
        .select_from(Item)
        .where(Item.workspace_id == workspace_id, Item.external_xid == xid)
    )
    if duplicate:
        raise AppError(
            "external_xid_exists",
            f"external_xid {xid!r} already exists in this workspace.",
            409,
            details={"external_xid": xid},
        )

    item = Item(
        workspace_id=workspace_id,
        external_xid=xid,
        lineage_id=uuid.uuid4(),
        item_type_sid=item_type_sid,
        library_id=library_id,
        name=name,
        version_label="1",
        version_num=1,
        is_latest=True,
        status=VersionStatus.IN_WORK,
        is_frozen=False,
        attributes=dict(attributes or {}),
        created_by=actor.id,
    )
    session.add(item)
    await session.flush()
    await log_audit(
        session,
        workspace_id=workspace_id,
        actor=actor,
        action="create_item",
        object_type="item",
        object_id=item.id,
        object_external_xid=item.external_xid,
        before=None,
        after=item_snapshot(item),
    )
    await session.commit()
    await session.refresh(item)
    return item


async def update_item(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    name: str | None,
    attributes: dict[str, Any] | None,
    actor: User,
    reason: str | None = None,
) -> Item:
    item = await _get_item(session, workspace_id, item_id)
    await ensure_library_permission(session, actor, item.library_id, Permission.WRITE)
    ensure_item_mutable(item)

    before = item_snapshot(item)
    new_attributes = apply_attribute_patch(item.attributes or {}, attributes) if attributes is not None else dict(item.attributes or {})
    if name is not None:
        item.name = name
    item.attributes = new_attributes
    after = item_snapshot(item)

    if before != after:
        await log_audit(
            session,
            workspace_id=workspace_id,
            actor=actor,
            action="update_item",
            object_type="item",
            object_id=item.id,
            object_external_xid=item.external_xid,
            before=before,
            after=after,
            reason=reason,
        )
    await session.commit()
    await session.refresh(item)
    return item


async def release_item(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    actor: User,
    reason: str | None = None,
) -> Item:
    item = await _get_item(session, workspace_id, item_id)
    await ensure_library_permission(session, actor, item.library_id, Permission.RELEASE)
    ensure_item_mutable(item, action_hint="发布")

    before = item_snapshot(item)
    item.status = VersionStatus.RELEASED
    item.is_frozen = True
    after = item_snapshot(item)
    await log_audit(
        session,
        workspace_id=workspace_id,
        actor=actor,
        action="release_item",
        object_type="item",
        object_id=item.id,
        object_external_xid=item.external_xid,
        before=before,
        after=after,
        reason=reason,
    )
    await session.commit()
    await session.refresh(item)
    return item


async def create_new_version(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    actor: User,
    reason: str | None = None,
) -> Item:
    """基于指定版本创建新草稿版本（同 lineage，version_num+1，is_latest=True）。"""
    source = await _get_item(session, workspace_id, item_id)
    await ensure_library_permission(session, actor, source.library_id, Permission.WRITE)

    lineage_items = list(
        (
            await session.execute(
                select(Item).where(Item.workspace_id == workspace_id, Item.lineage_id == source.lineage_id)
            )
        ).scalars()
    )
    next_num = max((int(i.version_num) for i in lineage_items), default=int(source.version_num)) + 1

    # external_xid 唯一约束 → 新版本使用派生根 ID（保证可读且唯一）
    base_xid = source.external_xid
    candidate = f"{base_xid}-v{next_num}"
    suffix = 1
    while await session.scalar(
        select(func.count()).select_from(Item).where(Item.workspace_id == workspace_id, Item.external_xid == candidate)
    ):
        suffix += 1
        candidate = f"{base_xid}-v{next_num}-{suffix}"

    before = item_snapshot(source)
    for old in lineage_items:
        old.is_latest = False

    new_item = Item(
        workspace_id=workspace_id,
        external_xid=candidate,
        lineage_id=source.lineage_id,
        item_type_sid=source.item_type_sid,
        library_id=source.library_id,
        name=source.name,
        version_label=str(next_num),
        version_num=next_num,
        is_latest=True,
        status=VersionStatus.IN_WORK,
        is_frozen=False,
        attributes=dict(source.attributes or {}),
        desc_format=source.desc_format,
        desc_plain=source.desc_plain,
        desc_raw_ref=source.desc_raw_ref,
        created_by=actor.id,
    )
    session.add(new_item)
    await session.flush()
    await log_audit(
        session,
        workspace_id=workspace_id,
        actor=actor,
        action="create_new_version",
        object_type="item",
        object_id=new_item.id,
        object_external_xid=new_item.external_xid,
        before=before,
        after=item_snapshot(new_item),
        reason=reason,
    )
    await session.commit()
    await session.refresh(new_item)
    return new_item


# ---------------------------------------------------------------------------
# 边（Part）写操作
# ---------------------------------------------------------------------------


async def create_edge(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    owner_item_id: uuid.UUID,
    def_item_id: uuid.UUID,
    part_type_sid: str,
    external_xid: str | None,
    part_name: str | None,
    attributes: dict[str, Any],
    actor: User,
) -> Part:
    owner = await _get_item(session, workspace_id, owner_item_id)
    target = await _get_item(session, workspace_id, def_item_id)
    await ensure_library_permission(session, actor, owner.library_id, Permission.WRITE)
    ensure_item_mutable(owner, action_hint="新增边")

    part_type = (
        await session.execute(
            select(MetaPartType).where(MetaPartType.workspace_id == workspace_id, MetaPartType.sid == part_type_sid)
        )
    ).scalar_one_or_none()
    if part_type is None:
        raise AppError(
            "unknown_part_type_sid",
            f"PartType {part_type_sid!r} does not exist in this workspace's meta model.",
            400,
            details={"part_type_sid": part_type_sid},
        )
    if part_type.owner_item_type_sid != owner.item_type_sid:
        raise AppError(
            "edge_type_mismatch",
            f"PartType {part_type_sid!r} requires owner type {part_type.owner_item_type_sid!r}, got {owner.item_type_sid!r}.",
            400,
            details={"part_type_sid": part_type_sid, "owner_item_type_sid": owner.item_type_sid},
        )

    xid = (external_xid or "").strip() or f"{part_type_sid.lower()}-{uuid.uuid4().hex[:8]}"
    duplicate = await session.scalar(
        select(func.count())
        .select_from(Part)
        .where(Part.workspace_id == workspace_id, Part.external_xid == xid)
    )
    if duplicate:
        raise AppError(
            "external_xid_exists",
            f"Part external_xid {xid!r} already exists in this workspace.",
            409,
            details={"external_xid": xid},
        )

    part = Part(
        workspace_id=workspace_id,
        external_xid=xid,
        part_type_sid=part_type_sid,
        owner_item_id=owner.id,
        def_item_id=target.id,
        part_name=part_name,
        sort_order=0,
        attributes=dict(attributes or {}),
    )
    session.add(part)
    await session.flush()
    await log_audit(
        session,
        workspace_id=workspace_id,
        actor=actor,
        action="create_part",
        object_type="part",
        object_id=part.id,
        object_external_xid=part.external_xid,
        before=None,
        after=part_snapshot(part),
    )
    await session.commit()
    await session.refresh(part)
    return part


async def update_edge(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    part_id: uuid.UUID,
    part_name: str | None,
    attributes: dict[str, Any] | None,
    actor: User,
    reason: str | None = None,
) -> Part:
    part = await _get_part(session, workspace_id, part_id)
    owner = await _get_item(session, workspace_id, part.owner_item_id)
    await ensure_library_permission(session, actor, owner.library_id, Permission.WRITE)
    ensure_item_mutable(owner, action_hint="修改边")

    before = part_snapshot(part)
    if part_name is not None:
        part.part_name = part_name
    if attributes is not None:
        part.attributes = apply_attribute_patch(part.attributes or {}, attributes)
    after = part_snapshot(part)

    if before != after:
        await log_audit(
            session,
            workspace_id=workspace_id,
            actor=actor,
            action="update_part",
            object_type="part",
            object_id=part.id,
            object_external_xid=part.external_xid,
            before=before,
            after=after,
            reason=reason,
        )
    await session.commit()
    await session.refresh(part)
    return part


async def delete_edge(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    part_id: uuid.UUID,
    actor: User,
    reason: str | None = None,
) -> None:
    part = await _get_part(session, workspace_id, part_id)
    owner = await _get_item(session, workspace_id, part.owner_item_id)
    await ensure_library_permission(session, actor, owner.library_id, Permission.WRITE)
    ensure_item_mutable(owner, action_hint="删除边")

    before = part_snapshot(part)
    await log_audit(
        session,
        workspace_id=workspace_id,
        actor=actor,
        action="delete_part",
        object_type="part",
        object_id=part.id,
        object_external_xid=part.external_xid,
        before=before,
        after=None,
        reason=reason,
    )
    await session.delete(part)
    await session.commit()


# ---------------------------------------------------------------------------
# 历史与审计查询
# ---------------------------------------------------------------------------


async def list_lineage_versions(session: AsyncSession, item: Item) -> list[Item]:
    rows = (
        await session.execute(
            select(Item)
            .where(Item.workspace_id == item.workspace_id, Item.lineage_id == item.lineage_id)
            .order_by(Item.version_num.desc(), Item.created_at.desc())
        )
    ).scalars()
    return list(rows)


async def list_audit_logs(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    object_type: str | None = None,
    object_id: uuid.UUID | None = None,
    object_external_xid: str | None = None,
    ids: list[uuid.UUID] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[AuditLog], int]:
    conditions = [AuditLog.workspace_id == workspace_id]
    if object_type is not None:
        conditions.append(AuditLog.object_type == object_type)
    if object_id is not None:
        conditions.append(AuditLog.object_id == object_id)
    if object_external_xid is not None:
        conditions.append(AuditLog.object_external_xid == object_external_xid)
    if ids is not None:
        if not ids:
            return [], 0
        conditions.append(AuditLog.object_id.in_(ids))

    total = int(
        await session.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0
    )
    rows = (
        await session.execute(
            select(AuditLog)
            .where(*conditions)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    return list(rows), total


async def actor_username_map(session: AsyncSession, logs: list[AuditLog]) -> dict[uuid.UUID, str]:
    actor_ids = {log.actor_user_id for log in logs if log.actor_user_id is not None}
    if not actor_ids:
        return {}
    rows = (
        await session.execute(select(User.id, User.username).where(User.id.in_(actor_ids)))
    ).all()
    return {row[0]: row[1] for row in rows}


def audit_to_dict(log: AuditLog, actor_map: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {
        "id": str(log.id),
        "action": log.action,
        "object_type": log.object_type,
        "object_id": str(log.object_id) if log.object_id else None,
        "object_external_xid": log.object_external_xid,
        "actor_user_id": str(log.actor_user_id) if log.actor_user_id else None,
        "actor_username": actor_map.get(log.actor_user_id) if log.actor_user_id else None,
        "before_json": log.before_json,
        "after_json": log.after_json,
        "reason": log.reason,
        "created_at": _iso(log.created_at),
    }


def item_to_write_dict(item: Item) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "workspace_id": str(item.workspace_id),
        "external_xid": item.external_xid,
        "lineage_id": str(item.lineage_id),
        "item_type_sid": item.item_type_sid,
        "name": item.name,
        "version_label": item.version_label,
        "version_num": int(item.version_num),
        "is_latest": bool(item.is_latest),
        "status": item.status.value if isinstance(item.status, VersionStatus) else str(item.status),
        "is_frozen": bool(item.is_frozen),
        "library_id": str(item.library_id) if item.library_id else None,
        "attributes": dict(item.attributes or {}),
        "updated_at": _iso(item.updated_at),
    }


def part_to_write_dict(part: Part) -> dict[str, Any]:
    return {
        "id": str(part.id),
        "workspace_id": str(part.workspace_id),
        "external_xid": part.external_xid,
        "part_type_sid": part.part_type_sid,
        "owner_item_id": str(part.owner_item_id),
        "def_item_id": str(part.def_item_id) if part.def_item_id else None,
        "part_name": part.part_name,
        "sort_order": int(part.sort_order),
        "attributes": dict(part.attributes or {}),
        "created_at": _iso(part.created_at),
    }
