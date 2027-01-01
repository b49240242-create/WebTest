"""视图配置 API（TASK-015）：Grid 矩阵的列/筛选/排序配置持久化。"""
from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.meta import get_workspace_or_404
from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.models import ViewConfig
from app.models.enums import ViewType
from app.schemas.export import (
    VIEW_CONFIG_MAX_BYTES,
    ViewConfigCreate,
    ViewConfigListResponse,
    ViewConfigOut,
)

router = APIRouter(prefix="/workspaces/{workspace_id}")

_VIEW_TYPES = {vt.value for vt in ViewType}


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _to_out(row: ViewConfig) -> ViewConfigOut:
    return ViewConfigOut(
        id=str(row.id),
        workspace_id=str(row.workspace_id),
        name=row.name,
        view_type=row.view_type.value if not isinstance(row.view_type, str) else row.view_type,
        config=row.config or {},
        is_shared=bool(row.is_shared),
        created_at=_iso(row.created_at),
        updated_at=_iso(row.updated_at),
    )


async def _get_view_or_404(
    session: AsyncSession, workspace_id: uuid.UUID, view_id: uuid.UUID
) -> ViewConfig:
    view = await session.get(ViewConfig, view_id)
    if view is None or view.workspace_id != workspace_id:
        raise AppError(
            "view_not_found",
            f"View config {view_id} was not found in workspace {workspace_id}.",
            404,
            details={"view_id": str(view_id)},
        )
    return view


def _validate_config_payload(config: dict) -> None:
    size = len(json.dumps(config, ensure_ascii=False, default=str).encode("utf-8"))
    if size > VIEW_CONFIG_MAX_BYTES:
        raise AppError(
            "view_config_too_large",
            f"View config payload exceeds {VIEW_CONFIG_MAX_BYTES // 1024} KiB limit.",
            400,
            details={"size_bytes": size, "limit_bytes": VIEW_CONFIG_MAX_BYTES},
        )


@router.get(
    "/views",
    response_model=ViewConfigListResponse,
    summary="视图配置列表（可按 view_type 过滤，grid/graph/chart/check）",
)
async def list_views(
    workspace_id: uuid.UUID,
    view_type: str | None = Query(default=None, max_length=32),
    session: AsyncSession = Depends(get_db_session),
) -> ViewConfigListResponse:
    await get_workspace_or_404(session, workspace_id)
    conditions = [ViewConfig.workspace_id == workspace_id]
    if view_type is not None:
        if view_type not in _VIEW_TYPES:
            raise AppError(
                "invalid_view_type",
                f"Unknown view_type {view_type!r}; expected one of: {', '.join(sorted(_VIEW_TYPES))}.",
                400,
                details={"view_type": view_type, "allowed": sorted(_VIEW_TYPES)},
            )
        conditions.append(ViewConfig.view_type == ViewType(view_type))
    rows = (
        await session.execute(
            select(ViewConfig)
            .where(*conditions)
            .order_by(ViewConfig.updated_at.desc(), ViewConfig.name.asc())
        )
    ).scalars()
    items = [_to_out(row) for row in rows]
    return ViewConfigListResponse(items=items, total=len(items))


@router.post("/views", response_model=ViewConfigOut, summary="保存视图配置")
async def create_view(
    workspace_id: uuid.UUID,
    request: ViewConfigCreate,
    session: AsyncSession = Depends(get_db_session),
) -> ViewConfigOut:
    workspace = await get_workspace_or_404(session, workspace_id)
    _validate_config_payload(request.config)
    view = ViewConfig(
        workspace_id=workspace.id,
        name=request.name.strip(),
        view_type=ViewType(request.view_type),
        config=request.config,
        is_shared=request.is_shared,
    )
    session.add(view)
    await session.commit()
    await session.refresh(view)
    return _to_out(view)


@router.delete("/views/{view_id}", status_code=204, summary="删除视图配置")
async def delete_view(
    workspace_id: uuid.UUID,
    view_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await get_workspace_or_404(session, workspace_id)
    view = await _get_view_or_404(session, workspace_id, view_id)
    await session.execute(delete(ViewConfig).where(ViewConfig.id == view.id))
    await session.commit()
