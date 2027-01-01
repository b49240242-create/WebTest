"""Item 查询接口：单对象详情、下行子节点分组懒加载、上行反向引用、全局模糊搜索（TASK-009）。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.models import Item, Library, MetaItemType, Part
from app.models.enums import VersionStatus
from app.schemas.items import (
    BoundAttributeDef,
    ChildGroup,
    ChildrenOut,
    EdgeChildPair,
    EdgeOwnerPair,
    EdgePartInfo,
    EdgeTypeCount,
    ItemDetailOut,
    ItemSearchOut,
    ItemSummary,
    ReferencesOut,
)
from app.api.v1.meta import get_workspace_or_404

router = APIRouter(prefix="/workspaces/{workspace_id}")

_LIMIT_DESC = "页大小（1..200）"


def _item_summary(item: Item, library_name: str | None) -> ItemSummary:
    return ItemSummary(
        id=item.id,
        workspace_id=item.workspace_id,
        external_xid=item.external_xid,
        item_type_sid=item.item_type_sid,
        name=item.name,
        version_label=item.version_label,
        version_num=item.version_num,
        is_latest=bool(item.is_latest),
        status=item.status.value if isinstance(item.status, VersionStatus) else str(item.status),
        desc_format=item.desc_format.value if not isinstance(item.desc_format, str) else item.desc_format,
        library_name=library_name,
    )


def _grid_enrichment(item: Item) -> dict:
    """Grid 矩阵扩展字段：字符串化属性值 + 计数（由调用方传入的映射回填）。"""
    attrs: dict[str, str] = {}
    for key, value in (item.attributes or {}).items():
        if isinstance(value, bool):
            attrs[key] = "true" if value else "false"
        elif isinstance(value, (str, int, float)):
            attrs[key] = str(value)
        elif value is not None:
            attrs[key] = str(value)
    return {"attributes": attrs}


def _attach_grid_counts(summary: ItemSummary, outgoing: int, incoming: int) -> ItemSummary:
    summary.outgoing_total = outgoing
    summary.incoming_total = incoming
    return summary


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


async def _library_name_map(session: AsyncSession, workspace_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = (
        await session.execute(select(Library.id, Library.name).where(Library.workspace_id == workspace_id))
    ).all()
    return {row[0]: row[1] for row in rows}


def _validate_status(status: str) -> VersionStatus:
    try:
        return VersionStatus(status)
    except ValueError as exc:
        raise AppError(
            "invalid_status",
            f"Unknown status filter {status!r}; expected one of: "
            + ", ".join(m.value for m in VersionStatus) + ".",
            400,
            details={"status": status, "allowed": [m.value for m in VersionStatus]},
        ) from exc


async def _validate_item_type_sid(session: AsyncSession, workspace_id: uuid.UUID, sid: str) -> None:
    exists = await session.scalar(
        select(func.count()).select_from(MetaItemType).where(
            MetaItemType.workspace_id == workspace_id, MetaItemType.sid == sid
        )
    )
    if not exists:
        raise AppError(
            "unknown_item_type_sid",
            f"ItemType {sid!r} does not exist in this workspace's meta model.",
            400,
            details={"item_type_sid": sid},
        )


@router.get(
    "/items",
    response_model=ItemSearchOut,
    summary="全局模糊搜索 / 列表（名称、external_xid 模糊；item_type_sid、status 精确过滤）",
)
async def search_items(
    workspace_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=200, description="对名称与 external_xid 做不区分大小写模糊匹配"),
    item_type_sid: str | None = Query(default=None, max_length=128),
    status: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200, description=_LIMIT_DESC),
    offset: int = Query(default=0, ge=0),
    include_counts: bool = Query(default=False, description="Grid 矩阵模式：附带属性值与上下行边计数"),
    session: AsyncSession = Depends(get_db_session),
) -> ItemSearchOut:
    await get_workspace_or_404(session, workspace_id)

    conditions = [Item.workspace_id == workspace_id]
    if q:
        needle = f"%{q}%"
        conditions.append(or_(Item.name.ilike(needle), Item.external_xid.ilike(needle)))
    if item_type_sid is not None:
        await _validate_item_type_sid(session, workspace_id, item_type_sid)
        conditions.append(Item.item_type_sid == item_type_sid)
    if status is not None:
        conditions.append(Item.status == _validate_status(status))

    total = await session.scalar(
        select(func.count()).select_from(Item).where(*conditions)
    )
    rows = (
        await session.execute(
            select(Item, Library.name)
            .join(Library, Item.library_id == Library.id, isouter=True)
            .where(*conditions)
            .order_by(Item.name.asc(), Item.external_xid.asc(), Item.id.asc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    lib_names = await _library_name_map(session, workspace_id)
    summaries = [
        _item_summary(row[0], row[1] or (lib_names.get(row[0].library_id) if row[0].library_id else None))
        for row in rows
    ]
    if include_counts and summaries:
        page_ids = [s.id for s in summaries]
        outgoing_map, incoming_map = await _page_edge_counts(session, workspace_id, page_ids)
        for row, summary in zip(rows, summaries):
            item = row[0]
            enrich = _grid_enrichment(item)
            summary.attributes = enrich["attributes"]
            summary.outgoing_total = outgoing_map.get(item.id, 0)
            summary.incoming_total = incoming_map.get(item.id, 0)
    items = summaries
    total = int(total or 0)
    return ItemSearchOut(
        items=items, total=total, limit=limit, offset=offset, has_more=offset + len(items) < total
    )


async def _page_edge_counts(
    session: AsyncSession, workspace_id: uuid.UUID, page_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, int]]:
    """对当前页对象做两次聚合查询，返回 (出边计数映射, 入边计数映射)。"""
    from app.models import Part

    outgoing_rows = (
        await session.execute(
            select(Part.owner_item_id, func.count())
            .where(Part.workspace_id == workspace_id, Part.owner_item_id.in_(page_ids))
            .group_by(Part.owner_item_id)
        )
    ).all()
    incoming_rows = (
        await session.execute(
            select(Part.def_item_id, func.count())
            .where(Part.workspace_id == workspace_id, Part.def_item_id.in_(page_ids))
            .group_by(Part.def_item_id)
        )
    ).all()
    return (
        {row[0]: int(row[1]) for row in outgoing_rows},
        {row[0]: int(row[1]) for row in incoming_rows},
    )


@router.get(
    "/items/{item_id}",
    response_model=ItemDetailOut,
    summary="单对象详情（含类型绑定属性定义与上下行边计数）",
)
async def get_item_detail(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> ItemDetailOut:
    await get_workspace_or_404(session, workspace_id)
    item = await _get_item_or_404(session, workspace_id, item_id)

    from app.models import MetaAttributeType, MetaPartType, MetaTypeAttribute
    from app.models.enums import BindingKind

    lib_names = await _library_name_map(session, workspace_id)

    type_rows = (
        await session.execute(
            select(MetaItemType.name)
            .where(MetaItemType.workspace_id == workspace_id, MetaItemType.sid == item.item_type_sid)
        )
    ).first()
    item_type_name = type_rows[0] if type_rows else None

    attr_defs = (
        await session.execute(
            select(MetaTypeAttribute, MetaAttributeType)
            .join(
                MetaAttributeType,
                (MetaTypeAttribute.workspace_id == MetaAttributeType.workspace_id)
                & (MetaTypeAttribute.attribute_type_sid == MetaAttributeType.sid),
            )
            .where(
                MetaTypeAttribute.workspace_id == workspace_id,
                MetaTypeAttribute.bind_type == BindingKind.ITEM,
                MetaTypeAttribute.owner_type_sid == item.item_type_sid,
            )
            .order_by(MetaTypeAttribute.sort_order.asc(), MetaTypeAttribute.attribute_type_sid.asc())
        )
    ).all()
    attribute_definitions = [
        BoundAttributeDef(
            attribute_type_sid=ta.attribute_type_sid,
            name=at.name,
            data_type=at.data_type.value if not isinstance(at.data_type, str) else at.data_type,
            is_required=bool(ta.is_required),
            is_primary=bool(ta.is_primary),
            sort_order=int(ta.sort_order),
            enum_values=at.enum_values,
            unit=at.unit,
        )
        for ta, at in attr_defs
    ]

    async def _edge_counts(column) -> list[EdgeTypeCount]:
        rows = (
            await session.execute(
                select(Part.part_type_sid, func.count())
                .join(
                    MetaPartType,
                    (Part.workspace_id == MetaPartType.workspace_id)
                    & (Part.part_type_sid == MetaPartType.sid),
                )
                .where(Part.workspace_id == workspace_id, column == item_id)
                .group_by(Part.part_type_sid)
                .order_by(func.count().desc(), Part.part_type_sid.asc())
            )
        ).all()
        name_map = {
            pt.sid: pt.name
            for pt in (
                await session.execute(
                    select(MetaPartType).where(MetaPartType.workspace_id == workspace_id)
                )
            ).scalars()
        }
        return [
            EdgeTypeCount(part_type_sid=sid, part_type_name=name_map.get(sid, sid), count=int(cnt))
            for sid, cnt in rows
        ]

    outgoing_counts = await _edge_counts(Part.owner_item_id)
    incoming_counts = await _edge_counts(Part.def_item_id)

    def _iso(value) -> str | None:
        return value.isoformat() if value is not None else None

    return ItemDetailOut(
        id=item.id,
        workspace_id=item.workspace_id,
        external_xid=item.external_xid,
        lineage_id=item.lineage_id,
        item_type_sid=item.item_type_sid,
        item_type_name=item_type_name,
        name=item.name,
        version_label=item.version_label,
        version_num=item.version_num,
        is_latest=bool(item.is_latest),
        status=item.status.value if isinstance(item.status, VersionStatus) else str(item.status),
        is_frozen=bool(item.is_frozen),
        library_id=item.library_id,
        library_name=lib_names.get(item.library_id) if item.library_id else None,
        attributes=item.attributes or {},
        attribute_definitions=attribute_definitions,
        desc_format=item.desc_format.value if not isinstance(item.desc_format, str) else item.desc_format,
        desc_plain=item.desc_plain,
        desc_raw_ref=item.desc_raw_ref,
        created_at=_iso(item.created_at),
        updated_at=_iso(item.updated_at),
        outgoing_counts=outgoing_counts,
        incoming_counts=incoming_counts,
        outgoing_total=sum(c.count for c in outgoing_counts),
        incoming_total=sum(c.count for c in incoming_counts),
    )


@router.get(
    "/items/{item_id}/children",
    response_model=ChildrenOut,
    summary="下行子节点分组懒加载（按 PartType 分组，每组独立分页）",
)
async def get_item_children(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200, description=_LIMIT_DESC + "（每组）"),
    offset: int = Query(default=0, ge=0, description="偏移量（每组）"),
    session: AsyncSession = Depends(get_db_session),
) -> ChildrenOut:
    await get_workspace_or_404(session, workspace_id)
    await _get_item_or_404(session, workspace_id, item_id)

    from app.models import MetaPartType

    pt_rows = (
        await session.execute(
            select(MetaPartType).where(MetaPartType.workspace_id == workspace_id)
        )
    ).scalars()
    pt_names = {pt.sid: pt.name for pt in pt_rows}

    counts = (
        await session.execute(
            select(Part.part_type_sid, func.count())
            .where(Part.workspace_id == workspace_id, Part.owner_item_id == item_id)
            .group_by(Part.part_type_sid)
            .order_by(func.count().desc(), Part.part_type_sid.asc())
        )
    ).all()

    lib_names = await _library_name_map(session, workspace_id)
    groups: list[ChildGroup] = []
    total_edges = 0
    for sid, cnt in counts:
        cnt = int(cnt)
        total_edges += cnt
        edges = (
            await session.execute(
                select(Part, Item)
                .join(Item, Part.def_item_id == Item.id)
                .where(
                    Part.workspace_id == workspace_id,
                    Part.owner_item_id == item_id,
                    Part.part_type_sid == sid,
                )
                .order_by(Part.sort_order.asc(), Item.name.asc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
        groups.append(
            ChildGroup(
                part_type_sid=sid,
                part_type_name=pt_names.get(sid, sid),
                total=cnt,
                limit=limit,
                offset=offset,
                has_more=offset + len(edges) < cnt,
                edges=[
                    EdgeChildPair(
                        part=EdgePartInfo(
                            id=part.id,
                            external_xid=part.external_xid,
                            part_type_sid=part.part_type_sid,
                            part_name=part.part_name,
                            sort_order=int(part.sort_order),
                        ),
                        child=_item_summary(child, lib_names.get(child.library_id) if child.library_id else None),
                    )
                    for part, child in edges
                ],
            )
        )
    return ChildrenOut(groups=groups, total_edges=total_edges)


@router.get(
    "/items/{item_id}/references",
    response_model=ReferencesOut,
    summary="上行反向引用（Where Used：哪些对象通过哪条边引用了当前对象）",
)
async def get_item_references(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200, description=_LIMIT_DESC),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> ReferencesOut:
    await get_workspace_or_404(session, workspace_id)
    await _get_item_or_404(session, workspace_id, item_id)

    total = await session.scalar(
        select(func.count())
        .select_from(Part)
        .where(Part.workspace_id == workspace_id, Part.def_item_id == item_id)
    )
    total = int(total or 0)

    lib_names = await _library_name_map(session, workspace_id)
    rows = (
        await session.execute(
            select(Part, Item)
            .join(Item, Part.owner_item_id == Item.id)
            .where(Part.workspace_id == workspace_id, Part.def_item_id == item_id)
            .order_by(Part.part_type_sid.asc(), Item.name.asc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    references = [
        EdgeOwnerPair(
            part=EdgePartInfo(
                id=part.id,
                external_xid=part.external_xid,
                part_type_sid=part.part_type_sid,
                part_name=part.part_name,
                sort_order=int(part.sort_order),
            ),
            owner=_item_summary(owner, lib_names.get(owner.library_id) if owner.library_id else None),
        )
        for part, owner in rows
    ]
    return ReferencesOut(
        references=references, total=total, limit=limit, offset=offset,
        has_more=offset + len(references) < total,
    )
