"""元模型字典、统计与角色映射 API（TASK-008）。

所有端点按 workspace 隔离（`/workspaces/{workspace_id}/meta/...`）：
前端只凭 `/meta/dictionary` 即可动态获知全部 ItemType / PartType / AttributeType、
枚举值与角色映射，禁止硬编码任何业务 SID。
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.models import (
    AttributeDataType,
    BindingKind,
    DescFormat,
    ImportJobStatus,
    IssueStatus,
    Item,
    Library,
    MetaAttributeType,
    MetaItemType,
    MetaObjType,
    MetaPartType,
    MetaTypeAttribute,
    Part,
    Permission,
    PrincipalType,
    RoleMapping,
    RunStatus,
    Severity,
    SourceType,
    VersionStatus,
    ViewType,
    Workspace,
)
from app.models.base import utcnow
from app.schemas.meta import (
    AttributeBindingRef,
    AttributeSummary,
    AttributeTypeListResponse,
    AttributeTypeOut,
    BoundAttributeOut,
    DataCounts,
    DescFormatCounts,
    EnumValuesOut,
    ItemTypeListResponse,
    ItemTypeOut,
    MetaCounts,
    MetaDictionaryOut,
    MetaSummaryOut,
    ObjTypeListResponse,
    ObjTypeOut,
    PartTypeListResponse,
    PartTypeOut,
    RoleMappingEntryIn,
    RoleMappingOut,
    RoleMappingProfileOut,
    RoleMappingUpdateRequest,
    TypeCount,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/meta", tags=["meta"])
global_router = APIRouter(prefix="/meta", tags=["meta"])

_MAX_ROLE_MAPPING_FILE_BYTES = 2 * 1024 * 1024

_WS_404 = {404: {"description": "workspace 不存在（workspace_not_found）"}}
_ROLE_400 = {400: {"description": "角色映射校验失败（duplicate_logical_role / unknown_target_sid）"}}
_ROLE_UPLOAD_RESPONSES = {
    400: {"description": "非法扩展名 / 空文件 / 非法 JSON / 字段校验失败"},
    413: {"description": "上传文件超过 2 MB 限制"},
}


def _enum_value(value: Any) -> Any:
    """枚举成员取 value，普通字符串原样返回。"""
    return value.value if hasattr(value, "value") else value


def _normalize_json_value(value: Any) -> Any:
    """还原历史数据中被重复 JSON 编码的标量/容器（如 '\"QM\"' → 'QM'）。"""
    if isinstance(value, str):
        stripped = value.strip()
        if len(stripped) >= 2 and (
            (stripped[0] == '"' and stripped[-1] == '"')
            or (stripped[0] == "{" and stripped[-1] == "}")
            or (stripped[0] == "[" and stripped[-1] == "]")
        ):
            try:
                return json.loads(stripped)
            except ValueError:
                return value
    return value


def _normalize_enum_values(value: Any) -> list[Any] | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value]
    if isinstance(value, list):
        return value
    return [value]


def _attribute_summary(attr: MetaAttributeType) -> AttributeSummary:
    return AttributeSummary(
        sid=attr.sid,
        name=attr.name,
        data_type=_enum_value(attr.data_type),
        enum_values=_normalize_enum_values(attr.enum_values),
        default_value=_normalize_json_value(attr.default_value),
        is_multivalue=bool(attr.is_multivalue),
        unit=attr.unit,
        description_plain=attr.description_plain,
    )


def _bound_attributes(
    bindings: Iterable[MetaTypeAttribute], attr_map: dict[str, MetaAttributeType]
) -> list[BoundAttributeOut]:
    out: list[BoundAttributeOut] = []
    for binding in bindings:
        attr = attr_map.get(binding.attribute_type_sid)
        if attr is None:  # 外键保证不会发生；防御性跳过
            continue
        base = _attribute_summary(attr).model_dump()
        out.append(
            BoundAttributeOut(
                **base,
                is_required=bool(binding.is_required),
                is_primary=bool(binding.is_primary),
                sort_order=int(binding.sort_order),
            )
        )
    return out


def _build_item_types(
    item_types: list[MetaItemType],
    bindings: list[MetaTypeAttribute],
    attr_map: dict[str, MetaAttributeType],
) -> list[ItemTypeOut]:
    by_owner: dict[str, list[MetaTypeAttribute]] = {}
    for binding in bindings:
        if _enum_value(binding.bind_type) == BindingKind.ITEM.value:
            by_owner.setdefault(binding.owner_type_sid, []).append(binding)
    return [
        ItemTypeOut(
            sid=it.sid,
            name=it.name,
            parent_sid=it.parent_sid,
            abstract=bool(it.abstract),
            default_view_id=it.default_view_id,
            icon=it.icon,
            description_plain=it.description_plain,
            attributes=_bound_attributes(by_owner.get(it.sid, []), attr_map),
        )
        for it in item_types
    ]


def _build_part_types(
    part_types: list[MetaPartType],
    item_types: list[MetaItemType],
    obj_types: list[MetaObjType],
    bindings: list[MetaTypeAttribute],
    attr_map: dict[str, MetaAttributeType],
) -> list[PartTypeOut]:
    item_names = {it.sid: it.name for it in item_types}
    obj_names = {obj.sid: obj.name for obj in obj_types}
    by_owner: dict[str, list[MetaTypeAttribute]] = {}
    for binding in bindings:
        if _enum_value(binding.bind_type) == BindingKind.PART.value:
            by_owner.setdefault(binding.owner_type_sid, []).append(binding)
    return [
        PartTypeOut(
            sid=pt.sid,
            name=pt.name,
            owner_item_type_sid=pt.owner_item_type_sid,
            owner_item_type_name=item_names.get(pt.owner_item_type_sid),
            def_obj_type_sid=pt.def_obj_type_sid,
            def_obj_type_name=obj_names.get(pt.def_obj_type_sid),
            multiplicity=pt.multiplicity,
            is_reference=bool(pt.is_reference),
            description_plain=pt.description_plain,
            attributes=_bound_attributes(by_owner.get(pt.sid, []), attr_map),
        )
        for pt in part_types
    ]


def _build_attribute_types(
    attribute_types: list[MetaAttributeType], bindings: list[MetaTypeAttribute]
) -> list[AttributeTypeOut]:
    refs: dict[str, list[AttributeBindingRef]] = {}
    for binding in bindings:
        refs.setdefault(binding.attribute_type_sid, []).append(
            AttributeBindingRef(
                bind_type=_enum_value(binding.bind_type),
                owner_type_sid=binding.owner_type_sid,
            )
        )
    out: list[AttributeTypeOut] = []
    for attr in attribute_types:
        out.append(
            AttributeTypeOut(
                **_attribute_summary(attr).model_dump(),
                bound_to=refs.get(attr.sid, []),
            )
        )
    return out


def _build_obj_types(obj_types: list[MetaObjType]) -> list[ObjTypeOut]:
    return [ObjTypeOut(sid=obj.sid, name=obj.name, description=obj.description) for obj in obj_types]


def _build_enums() -> EnumValuesOut:
    return EnumValuesOut(
        source_type=[m.value for m in SourceType],
        binding_kind=[m.value for m in BindingKind],
        attribute_data_type=[m.value for m in AttributeDataType],
        version_status=[m.value for m in VersionStatus],
        desc_format=[m.value for m in DescFormat],
        issue_status=[m.value for m in IssueStatus],
        severity=[m.value for m in Severity],
        view_type=[m.value for m in ViewType],
        run_status=[m.value for m in RunStatus],
        principal_type=[m.value for m in PrincipalType],
        permission=[m.value for m in Permission],
        import_job_status=[m.value for m in ImportJobStatus],
    )


def _build_role_profile(
    workspace: Workspace,
    mappings: list[RoleMapping],
    item_types: list[MetaItemType],
    part_types: list[MetaPartType],
    obj_types: list[MetaObjType],
) -> RoleMappingProfileOut:
    item_names = {it.sid: it.name for it in item_types}
    part_names = {pt.sid: pt.name for pt in part_types}
    obj_names = {obj.sid: obj.name for obj in obj_types}
    roles: list[RoleMappingOut] = []
    warnings: list[str] = []
    for mapping in sorted(mappings, key=lambda m: m.logical_role):
        if mapping.target_sid in item_names:
            kind: Any = "item_type"
            name: str | None = item_names[mapping.target_sid]
            exists = True
        elif mapping.target_sid in part_names:
            kind = "part_type"
            name = part_names[mapping.target_sid]
            exists = True
        elif mapping.target_sid in obj_names:
            kind = "obj_type"
            name = obj_names[mapping.target_sid]
            exists = True
        else:
            kind = None
            name = None
            exists = False
            warnings.append(
                f"Role '{mapping.logical_role}' targets unknown SID '{mapping.target_sid}'."
            )
        roles.append(
            RoleMappingOut(
                logical_role=mapping.logical_role,
                target_sid=mapping.target_sid,
                description=mapping.description,
                target_exists=exists,
                target_kind=kind,
                target_name=name,
            )
        )
    meta = workspace.metadata_json if isinstance(workspace.metadata_json, dict) else {}
    profile_info = meta.get("roleMappingProfile")
    if not isinstance(profile_info, dict):
        profile_info = {}
    return RoleMappingProfileOut(
        workspace_id=workspace.id,
        profile=profile_info.get("profile"),
        description=profile_info.get("description"),
        roles=roles,
        warnings=warnings,
    )


async def get_workspace_or_404(session: AsyncSession, workspace_id: UUID) -> Workspace:
    """按 ID 取 workspace；不存在时抛统一 404（供 meta / workspaces 路由共用）。"""
    workspace = await session.get(Workspace, workspace_id)
    if workspace is None:
        raise AppError(
            "workspace_not_found",
            f"Workspace {workspace_id} was not found.",
            404,
            details={"workspace_id": str(workspace_id)},
        )
    return workspace


async def _fetch_meta_rows(session: AsyncSession, workspace_id: UUID) -> dict[str, list[Any]]:
    """一次性读取该 workspace 的全部元模型行（稳定按 sid / 绑定顺序排序）。"""
    obj_types = list(
        (
            await session.scalars(
                select(MetaObjType)
                .where(MetaObjType.workspace_id == workspace_id)
                .order_by(MetaObjType.sid)
            )
        ).all()
    )
    item_types = list(
        (
            await session.scalars(
                select(MetaItemType)
                .where(MetaItemType.workspace_id == workspace_id)
                .order_by(MetaItemType.sid)
            )
        ).all()
    )
    part_types = list(
        (
            await session.scalars(
                select(MetaPartType)
                .where(MetaPartType.workspace_id == workspace_id)
                .order_by(MetaPartType.sid)
            )
        ).all()
    )
    attribute_types = list(
        (
            await session.scalars(
                select(MetaAttributeType)
                .where(MetaAttributeType.workspace_id == workspace_id)
                .order_by(MetaAttributeType.sid)
            )
        ).all()
    )
    bindings = list(
        (
            await session.scalars(
                select(MetaTypeAttribute)
                .where(MetaTypeAttribute.workspace_id == workspace_id)
                .order_by(
                    MetaTypeAttribute.bind_type,
                    MetaTypeAttribute.owner_type_sid,
                    MetaTypeAttribute.sort_order,
                    MetaTypeAttribute.attribute_type_sid,
                )
            )
        ).all()
    )
    role_mappings = list(
        (
            await session.scalars(
                select(RoleMapping)
                .where(RoleMapping.workspace_id == workspace_id)
                .order_by(RoleMapping.logical_role)
            )
        ).all()
    )
    return {
        "obj_types": obj_types,
        "item_types": item_types,
        "part_types": part_types,
        "attribute_types": attribute_types,
        "bindings": bindings,
        "role_mappings": role_mappings,
    }


def _attr_map(rows: dict[str, list[Any]]) -> dict[str, MetaAttributeType]:
    return {attr.sid: attr for attr in rows["attribute_types"]}


async def _build_summary(session: AsyncSession, workspace: Workspace) -> MetaSummaryOut:
    workspace_id = workspace.id
    rows = await _fetch_meta_rows(session, workspace_id)

    libraries_count = int(
        await session.scalar(
            select(func.count()).select_from(Library).where(Library.workspace_id == workspace_id)
        )
        or 0
    )
    items_count = int(
        await session.scalar(
            select(func.count()).select_from(Item).where(Item.workspace_id == workspace_id)
        )
        or 0
    )
    parts_count = int(
        await session.scalar(
            select(func.count()).select_from(Part).where(Part.workspace_id == workspace_id)
        )
        or 0
    )

    item_counts = {
        sid: int(count)
        for sid, count in (
            await session.execute(
                select(Item.item_type_sid, func.count())
                .where(Item.workspace_id == workspace_id)
                .group_by(Item.item_type_sid)
            )
        ).all()
    }
    part_counts = {
        sid: int(count)
        for sid, count in (
            await session.execute(
                select(Part.part_type_sid, func.count())
                .where(Part.workspace_id == workspace_id)
                .group_by(Part.part_type_sid)
            )
        ).all()
    }
    desc_format_counts = {member.value: 0 for member in DescFormat}
    for key, count in (
        await session.execute(
            select(Item.desc_format, func.count())
            .where(Item.workspace_id == workspace_id)
            .group_by(Item.desc_format)
        )
    ).all():
        desc_format_counts[_enum_value(key)] = int(count)

    items_by_type = sorted(
        (
            TypeCount(sid=it.sid, name=it.name, count=item_counts.get(it.sid, 0))
            for it in rows["item_types"]
        ),
        key=lambda x: (-x.count, x.sid),
    )
    parts_by_type = sorted(
        (
            TypeCount(sid=pt.sid, name=pt.name, count=part_counts.get(pt.sid, 0))
            for pt in rows["part_types"]
        ),
        key=lambda x: (-x.count, x.sid),
    )

    return MetaSummaryOut(
        workspace_id=workspace.id,
        workspace_name=workspace.name,
        source_type=_enum_value(workspace.source_type),
        meta_counts=MetaCounts(
            obj_types=len(rows["obj_types"]),
            item_types=len(rows["item_types"]),
            part_types=len(rows["part_types"]),
            attribute_types=len(rows["attribute_types"]),
            type_attributes=len(rows["bindings"]),
            role_mappings=len(rows["role_mappings"]),
        ),
        data_counts=DataCounts(libraries=libraries_count, items=items_count, parts=parts_count),
        desc_format_counts=DescFormatCounts(**desc_format_counts),
        items_by_type=items_by_type,
        parts_by_type=parts_by_type,
    )


def _build_dictionary(workspace: Workspace, rows: dict[str, list[Any]]) -> MetaDictionaryOut:
    attrs = _attr_map(rows)
    return MetaDictionaryOut(
        workspace_id=workspace.id,
        item_types=_build_item_types(rows["item_types"], rows["bindings"], attrs),
        part_types=_build_part_types(
            rows["part_types"], rows["item_types"], rows["obj_types"], rows["bindings"], attrs
        ),
        attribute_types=_build_attribute_types(rows["attribute_types"], rows["bindings"]),
        obj_types=_build_obj_types(rows["obj_types"]),
        role_mappings=_build_role_profile(
            workspace, rows["role_mappings"], rows["item_types"], rows["part_types"], rows["obj_types"]
        ),
        enums=_build_enums(),
    )


async def _apply_role_mappings(
    session: AsyncSession, workspace_id: UUID, payload: RoleMappingUpdateRequest
) -> RoleMappingProfileOut:
    """校验并整体替换角色映射（PUT 与 JSON 上传共用）。"""
    workspace = await get_workspace_or_404(session, workspace_id)
    rows = await _fetch_meta_rows(session, workspace_id)

    valid_sids = (
        {it.sid for it in rows["item_types"]}
        | {pt.sid for pt in rows["part_types"]}
        | {obj.sid for obj in rows["obj_types"]}
    )
    seen: set[str] = set()
    duplicates: set[str] = set()
    unknown: list[dict[str, str]] = []
    for entry in payload.roles:
        if entry.logical_role in seen:
            duplicates.add(entry.logical_role)
        seen.add(entry.logical_role)
        if entry.target_sid not in valid_sids:
            unknown.append({"logical_role": entry.logical_role, "target_sid": entry.target_sid})

    if duplicates:
        raise AppError(
            "duplicate_logical_role",
            "Duplicate logical_role values are not allowed.",
            400,
            details={"logical_roles": sorted(duplicates)},
        )
    if unknown:
        raise AppError(
            "unknown_target_sid",
            "One or more target_sid values do not exist in this workspace's meta model.",
            400,
            details={"unknown": unknown},
        )

    now = utcnow()
    try:
        await session.execute(delete(RoleMapping).where(RoleMapping.workspace_id == workspace_id))
        for entry in payload.roles:
            session.add(
                RoleMapping(
                    id=uuid.uuid4(),
                    workspace_id=workspace_id,
                    logical_role=entry.logical_role,
                    target_sid=entry.target_sid,
                    description=entry.description,
                    created_at=now,
                    updated_at=now,
                )
            )
        meta = dict(workspace.metadata_json) if isinstance(workspace.metadata_json, dict) else {}
        profile_name = payload.profile.strip() if isinstance(payload.profile, str) else ""
        profile_desc = payload.description.strip() if isinstance(payload.description, str) else ""
        meta["roleMappingProfile"] = {
            "profile": profile_name or None,
            "description": profile_desc or None,
            "updated_at": now.isoformat(),
        }
        workspace.metadata_json = meta
        await session.commit()
    except Exception:
        # 写事务任何一步失败都显式回滚，避免半成品映射残留到下一个请求会话
        await session.rollback()
        raise

    refreshed = await _fetch_meta_rows(session, workspace_id)
    return _build_role_profile(
        workspace,
        refreshed["role_mappings"],
        refreshed["item_types"],
        refreshed["part_types"],
        refreshed["obj_types"],
    )


# --------------------------------------------------------------------------- #
# 元模型统计 / 字典
# --------------------------------------------------------------------------- #


@router.get(
    "/summary",
    response_model=MetaSummaryOut,
    summary="元模型与数据规模统计",
    responses=_WS_404,
)
async def get_meta_summary(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> MetaSummaryOut:
    workspace = await get_workspace_or_404(session, workspace_id)
    return await _build_summary(session, workspace)


@router.get(
    "/dictionary",
    response_model=MetaDictionaryOut,
    summary="获取完整元模型字典（ItemType/PartType/AttributeType/ObjType/角色映射/枚举）",
    responses=_WS_404,
)
async def get_meta_dictionary(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> MetaDictionaryOut:
    workspace = await get_workspace_or_404(session, workspace_id)
    rows = await _fetch_meta_rows(session, workspace_id)
    return _build_dictionary(workspace, rows)


@router.get(
    "/item-types",
    response_model=ItemTypeListResponse,
    summary="ItemType 列表（含绑定的属性与枚举值）",
    responses=_WS_404,
)
async def list_item_types(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> ItemTypeListResponse:
    await get_workspace_or_404(session, workspace_id)
    rows = await _fetch_meta_rows(session, workspace_id)
    items = _build_item_types(rows["item_types"], rows["bindings"], _attr_map(rows))
    return ItemTypeListResponse(items=items, total=len(items))


@router.get(
    "/part-types",
    response_model=PartTypeListResponse,
    summary="PartType 列表（含 owner/def 名称与绑定属性）",
    responses=_WS_404,
)
async def list_part_types(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> PartTypeListResponse:
    await get_workspace_or_404(session, workspace_id)
    rows = await _fetch_meta_rows(session, workspace_id)
    items = _build_part_types(
        rows["part_types"],
        rows["item_types"],
        rows["obj_types"],
        rows["bindings"],
        _attr_map(rows),
    )
    return PartTypeListResponse(items=items, total=len(items))


@router.get(
    "/attribute-types",
    response_model=AttributeTypeListResponse,
    summary="AttributeType 列表（含枚举值与绑定引用）",
    responses=_WS_404,
)
async def list_attribute_types(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> AttributeTypeListResponse:
    await get_workspace_or_404(session, workspace_id)
    rows = await _fetch_meta_rows(session, workspace_id)
    items = _build_attribute_types(rows["attribute_types"], rows["bindings"])
    return AttributeTypeListResponse(items=items, total=len(items))


@router.get(
    "/obj-types",
    response_model=ObjTypeListResponse,
    summary="ObjType 列表",
    responses=_WS_404,
)
async def list_obj_types(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> ObjTypeListResponse:
    await get_workspace_or_404(session, workspace_id)
    rows = await _fetch_meta_rows(session, workspace_id)
    items = _build_obj_types(rows["obj_types"])
    return ObjTypeListResponse(items=items, total=len(items))


@router.get(
    "/enums",
    response_model=EnumValuesOut,
    summary="领域枚举字典（workspace 维度）",
    responses=_WS_404,
)
async def get_meta_enums(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> EnumValuesOut:
    await get_workspace_or_404(session, workspace_id)
    return _build_enums()


@global_router.get(
    "/enums",
    response_model=EnumValuesOut,
    summary="领域枚举字典（全局）",
)
async def get_global_enums() -> EnumValuesOut:
    return _build_enums()


# --------------------------------------------------------------------------- #
# 角色映射
# --------------------------------------------------------------------------- #


@router.get(
    "/role-mappings",
    response_model=RoleMappingProfileOut,
    summary="读取角色映射配置",
    responses=_WS_404,
)
async def get_role_mappings(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> RoleMappingProfileOut:
    workspace = await get_workspace_or_404(session, workspace_id)
    rows = await _fetch_meta_rows(session, workspace_id)
    return _build_role_profile(
        workspace,
        rows["role_mappings"],
        rows["item_types"],
        rows["part_types"],
        rows["obj_types"],
    )


@router.put(
    "/role-mappings",
    response_model=RoleMappingProfileOut,
    summary="整体替换角色映射配置（请求体与 roles.json 同构）",
    responses={**_WS_404, **_ROLE_400},
)
async def put_role_mappings(
    workspace_id: UUID,
    payload: RoleMappingUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> RoleMappingProfileOut:
    return await _apply_role_mappings(session, workspace_id, payload)


@router.post(
    "/role-mappings/import",
    response_model=RoleMappingProfileOut,
    summary="上传 JSON 角色映射配置文件（roles.json）",
    responses={**_WS_404, **_ROLE_UPLOAD_RESPONSES},
)
async def import_role_mappings(
    workspace_id: UUID,
    file: UploadFile = File(..., description="role mapping JSON 文件（.json，内容与 roles.json 同构）"),
    session: AsyncSession = Depends(get_db_session),
) -> RoleMappingProfileOut:
    await get_workspace_or_404(session, workspace_id)

    filename = (file.filename or "").replace("\\", "/").strip()
    if not filename or Path(filename).suffix.lower() != ".json":
        await file.close()
        raise AppError(
            "invalid_file_extension",
            "Role mapping upload must be a .json file.",
            400,
            details={"allowed_extensions": [".json"]},
        )

    raw = await file.read(_MAX_ROLE_MAPPING_FILE_BYTES + 1)
    await file.close()
    if len(raw) > _MAX_ROLE_MAPPING_FILE_BYTES:
        raise AppError(
            "payload_too_large",
            f"Role mapping file exceeds the {_MAX_ROLE_MAPPING_FILE_BYTES // (1024 * 1024)} MB limit.",
            413,
            details={"max_bytes": _MAX_ROLE_MAPPING_FILE_BYTES},
        )
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(
            "invalid_role_mapping_json",
            "Role mapping file must be UTF-8 encoded JSON.",
            400,
        ) from exc
    if not content.strip():
        raise AppError("invalid_role_mapping_json", "Role mapping file is empty.", 400)
    try:
        payload_obj = json.loads(content)
    except ValueError as exc:
        raise AppError(
            "invalid_role_mapping_json",
            f"Invalid JSON: {exc}",
            400,
        ) from exc
    if not isinstance(payload_obj, dict):
        raise AppError(
            "invalid_role_mapping_json",
            "Role mapping JSON root must be an object with a 'roles' array.",
            400,
        )
    try:
        payload = RoleMappingUpdateRequest.model_validate(payload_obj)
    except ValidationError as exc:
        raise AppError(
            "invalid_role_mapping_payload",
            "Role mapping JSON does not match the expected schema.",
            400,
            details=jsonable_encoder(exc.errors()),
        ) from exc
    return await _apply_role_mappings(session, workspace_id, payload)


__all__ = ["router", "global_router", "get_workspace_or_404", "RoleMappingEntryIn"]
