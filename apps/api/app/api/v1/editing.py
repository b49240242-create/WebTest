"""版本化编辑接口（TASK-018）：草稿创建、属性/边编辑、Release 冻结、新版本、版本历史与审计日志。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.meta import get_workspace_or_404
from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.core.security import get_current_user
from app.models import Item, User
from app.schemas.editing import (
    AuditLogListOut,
    AuditLogOut,
    ItemCreateRequest,
    ItemHistoryOut,
    ItemPatchRequest,
    ItemWriteOut,
    PartCreateRequest,
    PartPatchRequest,
    PartWriteOut,
    ReasonRequest,
)
from app.services import versioning

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["editing"])


async def _get_item_or_404(session: AsyncSession, workspace_id: uuid.UUID, item_id: uuid.UUID) -> Item:
    item = await session.get(Item, item_id)
    if item is None or item.workspace_id != workspace_id:
        raise AppError(
            "item_not_found",
            f"Item {item_id} was not found in workspace {workspace_id}.",
            404,
            details={"item_id": str(item_id), "workspace_id": str(workspace_id)},
        )
    return item


# ---------------------------------------------------------------------------
# Item 写操作
# ---------------------------------------------------------------------------


@router.post("/items", response_model=ItemWriteOut, status_code=201, summary="创建草稿对象")
async def create_item(
    workspace_id: uuid.UUID,
    payload: ItemCreateRequest,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ItemWriteOut:
    await get_workspace_or_404(session, workspace_id)
    item = await versioning.create_draft_item(
        session,
        workspace_id=workspace_id,
        item_type_sid=payload.item_type_sid,
        name=payload.name,
        external_xid=payload.external_xid,
        library_id=payload.library_id,
        attributes=payload.attributes,
        actor=current,
    )
    return ItemWriteOut(**versioning.item_to_write_dict(item))


@router.patch(
    "/items/{item_id}",
    response_model=ItemWriteOut,
    summary="原地修改名称/属性（已发布冻结 → 409 + next_action=create_new_version）",
)
async def patch_item(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: ItemPatchRequest,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ItemWriteOut:
    await get_workspace_or_404(session, workspace_id)
    item = await versioning.update_item(
        session,
        workspace_id=workspace_id,
        item_id=item_id,
        name=payload.name,
        attributes=payload.attributes,
        actor=current,
        reason=payload.reason,
    )
    return ItemWriteOut(**versioning.item_to_write_dict(item))


@router.post(
    "/items/{item_id}/release",
    response_model=ItemWriteOut,
    summary="发布并冻结版本（is_frozen=true，之后禁止原地修改）",
)
async def release_item_endpoint(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: ReasonRequest | None = None,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ItemWriteOut:
    await get_workspace_or_404(session, workspace_id)
    item = await versioning.release_item(
        session,
        workspace_id=workspace_id,
        item_id=item_id,
        actor=current,
        reason=payload.reason if payload else None,
    )
    return ItemWriteOut(**versioning.item_to_write_dict(item))


@router.post(
    "/items/{item_id}/new-version",
    response_model=ItemWriteOut,
    status_code=201,
    summary="基于当前对象创建新草稿版本（同 lineage，version_num+1）",
)
async def new_item_version(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: ReasonRequest | None = None,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ItemWriteOut:
    await get_workspace_or_404(session, workspace_id)
    item = await versioning.create_new_version(
        session,
        workspace_id=workspace_id,
        item_id=item_id,
        actor=current,
        reason=payload.reason if payload else None,
    )
    return ItemWriteOut(**versioning.item_to_write_dict(item))


@router.get(
    "/items/{item_id}/history",
    response_model=ItemHistoryOut,
    summary="版本历史（同 lineage 全部版本）+ 审计日志（含 JSON Diff）",
)
async def get_item_history(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=200),
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ItemHistoryOut:
    await get_workspace_or_404(session, workspace_id)
    item = await _get_item_or_404(session, workspace_id, item_id)

    versions = await versioning.list_lineage_versions(session, item)
    lineage_ids = [v.id for v in versions]
    logs, _total = await versioning.list_audit_logs(
        session,
        workspace_id=workspace_id,
        object_type="item",
        ids=lineage_ids,
        limit=limit,
        offset=0,
    )
    actor_map = await versioning.actor_username_map(session, logs)
    return ItemHistoryOut(
        item_id=str(item.id),
        lineage_id=str(item.lineage_id),
        versions=[ItemWriteOut(**versioning.item_to_write_dict(v)) for v in versions],
        audit_logs=[AuditLogOut(**versioning.audit_to_dict(log, actor_map)) for log in logs],
    )


# ---------------------------------------------------------------------------
# 边（Part）写操作
# ---------------------------------------------------------------------------


@router.post("/parts", response_model=PartWriteOut, status_code=201, summary="创建关联边（owner → def）")
async def create_part(
    workspace_id: uuid.UUID,
    payload: PartCreateRequest,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PartWriteOut:
    await get_workspace_or_404(session, workspace_id)
    part = await versioning.create_edge(
        session,
        workspace_id=workspace_id,
        owner_item_id=payload.owner_item_id,
        def_item_id=payload.def_item_id,
        part_type_sid=payload.part_type_sid,
        external_xid=payload.external_xid,
        part_name=payload.part_name,
        attributes=payload.attributes,
        actor=current,
    )
    return PartWriteOut(**versioning.part_to_write_dict(part))


@router.patch(
    "/parts/{part_id}",
    response_model=PartWriteOut,
    summary="修改边的名称/属性（owner 已冻结 → 409 + next_action=create_new_version）",
)
async def patch_part(
    workspace_id: uuid.UUID,
    part_id: uuid.UUID,
    payload: PartPatchRequest,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PartWriteOut:
    await get_workspace_or_404(session, workspace_id)
    part = await versioning.update_edge(
        session,
        workspace_id=workspace_id,
        part_id=part_id,
        part_name=payload.part_name,
        attributes=payload.attributes,
        actor=current,
        reason=payload.reason,
    )
    return PartWriteOut(**versioning.part_to_write_dict(part))


@router.delete("/parts/{part_id}", status_code=204, summary="删除关联边")
async def delete_part(
    workspace_id: uuid.UUID,
    part_id: uuid.UUID,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await get_workspace_or_404(session, workspace_id)
    await versioning.delete_edge(session, workspace_id=workspace_id, part_id=part_id, actor=current)


# ---------------------------------------------------------------------------
# 审计日志查询
# ---------------------------------------------------------------------------


@router.get("/audit-logs", response_model=AuditLogListOut, summary="审计日志列表（含 JSON Diff）")
async def list_audit_logs_endpoint(
    workspace_id: uuid.UUID,
    object_type: str | None = Query(default=None, max_length=50),
    object_id: uuid.UUID | None = Query(default=None),
    object_external_xid: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AuditLogListOut:
    await get_workspace_or_404(session, workspace_id)
    logs, total = await versioning.list_audit_logs(
        session,
        workspace_id=workspace_id,
        object_type=object_type,
        object_id=object_id,
        object_external_xid=object_external_xid,
        limit=limit,
        offset=offset,
    )
    actor_map = await versioning.actor_username_map(session, logs)
    items = [AuditLogOut(**versioning.audit_to_dict(log, actor_map)) for log in logs]
    return AuditLogListOut(
        items=items, total=total, limit=limit, offset=offset, has_more=offset + len(items) < total
    )
