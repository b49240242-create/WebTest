"""Excel 导出端点（TASK-015）：按列配置将过滤后的 Item 矩阵导出为 .xlsx。"""
from __future__ import annotations

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.items import _validate_status
from app.api.v1.meta import get_workspace_or_404
from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.models import Item, Library, MetaAttributeType, MetaItemType, MetaTypeAttribute, Part
from app.models.enums import BindingKind
from app.schemas.export import ExcelExportRequest, unix_ts
from app.services.export.excel_exporter import APP_NAME, build_items_workbook

router = APIRouter(prefix="/workspaces/{workspace_id}")


async def _validate_export_item_type(
    session: AsyncSession, workspace_id: uuid.UUID, sid: str
) -> None:
    exists = await session.scalar(
        select(func.count())
        .select_from(MetaItemType)
        .where(MetaItemType.workspace_id == workspace_id, MetaItemType.sid == sid)
    )
    if not exists:
        raise AppError(
            "unknown_item_type_sid",
            f"ItemType {sid!r} does not exist in this workspace's meta model.",
            400,
            details={"item_type_sid": sid},
        )


async def _validate_attribute_columns(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    item_type_sid: str | None,
    attribute_keys: list[str],
) -> list[str]:
    """校验属性列：item_type_sid 给定时属性必须绑定到该类型；返回告警列表。"""
    warnings: list[str] = []
    if not attribute_keys:
        return warnings

    bindings = set(
        (
            await session.execute(
                select(MetaTypeAttribute.attribute_type_sid).where(
                    MetaTypeAttribute.workspace_id == workspace_id,
                    MetaTypeAttribute.bind_type == BindingKind.ITEM,
                )
            )
        ).scalars()
    )
    known = set(
        (
            await session.execute(
                select(MetaAttributeType.sid).where(
                    MetaAttributeType.workspace_id == workspace_id
                )
            )
        ).scalars()
    )

    if item_type_sid:
        bound_to_type = set(
            (
                await session.execute(
                    select(MetaTypeAttribute.attribute_type_sid).where(
                        MetaTypeAttribute.workspace_id == workspace_id,
                        MetaTypeAttribute.bind_type == BindingKind.ITEM,
                        MetaTypeAttribute.owner_type_sid == item_type_sid,
                    )
                )
            ).scalars()
        )
        for key in attribute_keys:
            if key not in bound_to_type:
                warnings.append(
                    f"Attribute {key!r} is not bound to item type {item_type_sid!r}; "
                    "column may be empty."
                )
    else:
        for key in attribute_keys:
            if key not in known or key not in bindings:
                warnings.append(f"Attribute {key!r} is unknown in this workspace; column may be empty.")
    return warnings


async def _edge_count_map(
    session: AsyncSession, workspace_id: uuid.UUID, column, row_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """按行集合统计出边/入边计数（单次聚合查询，避免 N+1）。"""
    if not row_ids:
        return {}
    rows = (
        await session.execute(
            select(column, func.count())
            .where(
                Part.workspace_id == workspace_id,
                column.in_(row_ids),
            )
            .group_by(column)
        )
    ).all()
    return {row[0]: int(row[1]) for row in rows}


@router.post(
    "/export/excel",
    summary="Grid 矩阵导出 .xlsx（样式化表头 + 自动筛选 + Metadata 来源工作表）",
    responses={200: {"content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}}}},
)
async def export_excel(
    workspace_id: uuid.UUID,
    request: ExcelExportRequest,
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    workspace = await get_workspace_or_404(session, workspace_id)

    if request.item_type_sid is not None:
        await _validate_export_item_type(session, workspace_id, request.item_type_sid)
    status_enum = _validate_status(request.status) if request.status is not None else None

    attribute_keys = [col.key for col in request.columns if col.kind == "attribute"]
    warnings = await _validate_attribute_columns(
        session, workspace_id, request.item_type_sid, attribute_keys
    )

    # 行过滤条件（与 items 列表接口一致）
    conditions = [Item.workspace_id == workspace_id]
    if request.q:
        needle = f"%{request.q}%"
        conditions.append(or_(Item.name.ilike(needle), Item.external_xid.ilike(needle)))
    if request.item_type_sid is not None:
        conditions.append(Item.item_type_sid == request.item_type_sid)
    if request.status is not None:
        conditions.append(Item.status == status_enum)

    # 多取一行判断是否截断
    rows = (
        await session.execute(
            select(Item, Library.name)
            .join(Library, Item.library_id == Library.id, isouter=True)
            .where(*conditions)
            .order_by(Item.item_type_sid.asc(), Item.name.asc(), Item.external_xid.asc())
            .limit(request.max_rows + 1)
        )
    ).all()
    truncated = len(rows) > request.max_rows
    rows = rows[: request.max_rows]

    lib_names = {
        lib.id: lib.name
        for lib in (
            await session.execute(
                select(Library).where(Library.workspace_id == workspace_id)
            )
        ).scalars()
    }

    item_ids = [item.id for item, _ in rows]
    outgoing_map = await _edge_count_map(session, workspace_id, Part.owner_item_id, item_ids)
    incoming_map = await _edge_count_map(session, workspace_id, Part.def_item_id, item_ids)

    need_outgoing = any(c.kind == "count" and c.key == "outgoing_total" for c in request.columns)
    need_incoming = any(c.kind == "count" and c.key == "incoming_total" for c in request.columns)

    col_defs = [
        {"header": col.resolved_header, "kind": col.kind, "key": col.key}
        for col in request.columns
    ]

    row_values: list[list] = []
    for item, joined_lib_name in rows:
        values: list = []
        library_name = joined_lib_name or (
            lib_names.get(item.library_id) if item.library_id else None
        )
        for col in request.columns:
            if col.kind == "field":
                if col.key == "external_xid":
                    values.append(item.external_xid)
                elif col.key == "item_type_sid":
                    values.append(item.item_type_sid)
                elif col.key == "name":
                    values.append(item.name)
                elif col.key == "version_label":
                    values.append(item.version_label)
                elif col.key == "version_num":
                    values.append(int(item.version_num))
                elif col.key == "status":
                    values.append(
                        item.status.value if not isinstance(item.status, str) else item.status
                    )
                elif col.key == "is_latest":
                    values.append(bool(item.is_latest))
                elif col.key == "library_name":
                    values.append(library_name)
                elif col.key == "desc_format":
                    values.append(
                        item.desc_format.value
                        if not isinstance(item.desc_format, str)
                        else item.desc_format
                    )
                elif col.key == "updated_at":
                    values.append(
                        item.updated_at.strftime("%Y-%m-%d %H:%M:%S")
                        if item.updated_at
                        else ""
                    )
                else:  # 白名单校验兜底
                    values.append("")
            elif col.kind == "attribute":
                attr_value = (item.attributes or {}).get(col.key)
                values.append(
                    attr_value if isinstance(attr_value, (str, int, float)) else (
                        str(attr_value) if attr_value is not None else ""
                    )
                )
            else:  # count
                if col.key == "outgoing_total":
                    values.append(outgoing_map.get(item.id, 0) if need_outgoing else 0)
                else:
                    values.append(incoming_map.get(item.id, 0) if need_incoming else 0)
        row_values.append(values)

    if truncated:
        warnings.append(
            f"Result truncated to max_rows={request.max_rows}; narrow the filters to export the full set."
        )

    payload = build_items_workbook(
        title=request.title,
        workspace_name=workspace.name,
        columns=col_defs,
        rows=[],
        row_values=row_values,
        filters={
            "q": request.q,
            "item_type_sid": request.item_type_sid,
            "status": request.status,
        },
        truncated=truncated,
        warnings=warnings,
    )

    stamp = _export_filename(workspace.name)
    return Response(
        content=payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=\"{stamp}\"; filename*=UTF-8''{quote(stamp)}"},
    )


def _export_filename(workspace_name: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in workspace_name)[:40]
    return f"{APP_NAME}-export-{safe or 'grid'}-{unix_ts()}.xlsx"
