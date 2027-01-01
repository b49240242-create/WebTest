"""Workspace 与快照导入接口：SQLite（TASK-006）、XML（TASK-007）与 Workspace 管理（TASK-008）。"""
from __future__ import annotations

import json
import logging
import shutil
import uuid
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.meta import get_workspace_or_404
from app.core.config import Settings, get_settings
from app.core.db import get_db_session, get_session_factory
from app.core.exceptions import AppError
from app.models import (
    AuditLog,
    ConsistencyFinding,
    ConsistencyRun,
    DescFormat,
    Group,
    GroupMember,
    ImportJob,
    Issue,
    IssueRef,
    Item,
    Library,
    LibraryAcl,
    MetaAttributeType,
    MetaItemType,
    MetaObjType,
    MetaPartType,
    MetaTypeAttribute,
    Part,
    RoleMapping,
    SourceType,
    ViewConfig,
    Workspace,
)
from app.schemas.imports import ImportSummary, XmlImportSummary
from app.schemas.meta import DescFormatCounts, TypeCount
from app.schemas.workspaces import (
    WorkspaceCounts,
    WorkspaceDeleteResponse,
    WorkspaceDetail,
    WorkspaceListResponse,
    WorkspaceSummary,
)
from app.models.enums import ImportJobStatus
from app.services.importer.sqlite_importer import (
    ALLOWED_EXTENSIONS,
    SnapshotImportError,
    import_sqlite_snapshot,
)
from app.services.importer.sw_xml_importer import (
    ALLOWED_XML_EXTENSIONS,
    XmlImportError,
    import_model_exchange_xml,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _validate_filename(
    filename: str | None, allowed: frozenset[str] = ALLOWED_EXTENSIONS
) -> str:
    if not filename:
        raise AppError("invalid_file_extension", "Uploaded file has no filename.", 400)
    safe_name = Path(filename.replace("\\", "/")).name.strip()
    if not safe_name or safe_name in {".", ".."}:
        raise AppError("invalid_file_extension", "Uploaded file has an invalid filename.", 400)
    suffix = Path(safe_name).suffix.lower()
    if suffix not in allowed:
        raise AppError(
            "invalid_file_extension",
            f"Unsupported file extension {suffix or '(none)'!r}; expected one of: "
            + ", ".join(sorted(allowed))
            + ".",
            400,
            details={"filename": safe_name, "allowed_extensions": sorted(allowed)},
        )
    return safe_name


def _parse_adapter_config(raw: str | None) -> dict | None:
    if raw is None or raw.strip() == "":
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise AppError(
            "invalid_adapter_config",
            "adapter must be a valid JSON object string.",
            400,
            details={"reason": str(exc)},
        ) from exc
    if not isinstance(parsed, dict):
        raise AppError("invalid_adapter_config", "adapter must be a JSON object.", 400)
    return parsed


async def _save_upload(file: UploadFile, settings: Settings, safe_name: str) -> Path:
    upload_dir = Path(settings.data_dir) / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    destination = upload_dir / f"{uuid.uuid4().hex}_{safe_name}"
    max_bytes = settings.max_upload_mb * 1024 * 1024
    size = 0
    try:
        with destination.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise AppError(
                        "payload_too_large",
                        f"Uploaded file exceeds the {settings.max_upload_mb} MB limit.",
                        413,
                        details={"max_upload_mb": settings.max_upload_mb},
                    )
                out.write(chunk)
        if size == 0:
            raise AppError("empty_upload", "Uploaded file is empty.", 400)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    return destination




# --------------------------------------------------------------------------- #
# 异步导入（TASK-013）：mode=async 预创建 PENDING 作业，后台线程执行并回写进度
# --------------------------------------------------------------------------- #


def datetime_now_utc():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


def _run_async_import(
    kind: str,
    source_path: Path,
    original_filename: str,
    database_url: str,
    job_id: uuid.UUID,
    data_dir: str,
    workspace_name: str | None,
) -> None:
    """后台线程：执行导入并镜像进度到预创建的 import_jobs 行。"""
    import time as _time
    from datetime import datetime, timezone

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(database_url, future=True)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    logger.info("async import %s started (job=%s)", kind, job_id)
    started = datetime.now(timezone.utc)

    def cb(progress: int, table: str) -> None:
        try:
            with SessionLocal() as session:
                job = session.get(ImportJob, job_id)
                if job is not None:
                    job.status = ImportJobStatus.RUNNING
                    job.progress = max(0, min(int(progress), 99))
                    job.stats_json = {"current_table": table}
                    session.commit()
        except Exception:  # noqa: BLE001 - 进度回写失败不影响导入本身
            logger.exception("async import progress writeback failed (job=%s)", job_id)

    error: str | None = None
    summary: dict | None = None
    try:
        if kind == "sqlite":
            summary = import_sqlite_snapshot(
                source_path=source_path,
                original_filename=original_filename,
                database_url=database_url,
                workspace_name=workspace_name,
                progress_callback=cb,
            )
        else:
            summary = import_model_exchange_xml(
                source_path=source_path,
                original_filename=original_filename,
                database_url=database_url,
                workspace_name=workspace_name,
                rvf_store_dir=Path(data_dir) / "rvf",
                progress_callback=cb,
            )
    except Exception as exc:  # noqa: BLE001 - 任何失败都镜像到预创建作业
        error = str(exc)
        logger.exception("async import %s failed (job=%s)", kind, job_id)

    try:
        with SessionLocal() as session:
            job = session.get(ImportJob, job_id)
            if job is not None:
                if summary is not None:
                    job.status = ImportJobStatus.SUCCEEDED
                    job.progress = 100
                    job.workspace_id = uuid.UUID(str(summary.get("workspace_id")))
                    job.stats_json = summary
                    job.warnings_json = list(summary.get("warnings") or [])
                else:
                    job.status = ImportJobStatus.FAILED
                    job.error_message = (error or "unknown error")[:2000]
                job.finished_at = datetime.now(timezone.utc)
                session.commit()
            if summary is None:
                # 失败时清理上传文件；成功时保留（与同步模式行为一致）
                source_path.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        logger.exception("async import finalization failed (job=%s)", job_id)
    finally:
        engine.dispose()


@router.post(
    "/import/sqlite",
    response_model=ImportSummary,
    status_code=201,
    summary="导入 SQLite 快照（只读）",
    description=(
        "以只读模式（mode=ro）打开上传的 SQLite 快照，自动探测表结构/行数/外键，"
        "通过可配置 Adapter 映射导入 workspaces / meta_* / items / parts，并分批写入（默认每批 1000 行）。\n\n"
        "- 重复导入同一快照（SHA-256 与 Adapter 指纹均相同）不会重复写入，返回 200 与 `idempotent=true` 提示；\n"
        "- 新导入返回 201 与统计摘要（各表行数、未映射列、悬空边数量、耗时、Schema 探测结果）。\n\n"
        "`adapter` 为可选 JSON 对象：`{\"tables\": {\"items\": \"源表名\"}, "
        "\"columns\": {\"items\": {\"external_xid\": \"源列名\"}}}`，未指定项使用默认同名映射。"
    ),
    responses={
        200: {"model": ImportSummary, "description": "命中幂等，未重复写入"},
        400: {"description": "非法扩展名 / 损坏文件 / Adapter 配置或表结构不兼容"},
        413: {"description": "上传文件超过大小限制"},
    },
)
async def import_sqlite(
    response: Response,
    file: UploadFile = File(..., description="SQLite 快照文件（.sqlite / .sqlite3 / .db）"),
    adapter: str | None = Form(
        default=None,
        description="可选 Adapter 映射 JSON：{tables:{逻辑表:源表}, columns:{逻辑表:{逻辑列:源列}}}",
    ),
    workspace_name: str | None = Form(default=None, description="可选覆盖 workspace 名称"),
    mode: str = Form(default="sync", description="sync（默认，同步返回摘要）或 async（返回 job_id，用 SSE 订阅进度）"),
) -> ImportSummary | JSONResponse:
    settings = get_settings()
    safe_name = _validate_filename(file.filename)
    adapter_config = _parse_adapter_config(adapter)

    saved_path = await _save_upload(file, settings, safe_name)
    if mode == "async":
        job_id = uuid.uuid4()
        factory = get_session_factory()
        async with factory() as db:
            db.add(
                ImportJob(
                    id=job_id,
                    source_type=SourceType.SQLITE,
                    filename=safe_name,
                    status=ImportJobStatus.PENDING,
                    progress=0,
                    started_at=datetime_now_utc(),
                )
            )
            await db.commit()
        import threading

        threading.Thread(
            target=_run_async_import,
            args=("sqlite", saved_path, safe_name, settings.sync_database_url, job_id, settings.data_dir, workspace_name),
            daemon=True,
        ).start()
        return JSONResponse(
            status_code=202,
            content={
                "job_id": str(job_id),
                "status": "pending",
                "mode": "async",
                "filename": safe_name,
                "events_url": f"{settings.api_v1_prefix}/import-jobs/{job_id}/events",
            },
        )
    try:
        summary = await run_in_threadpool(
            import_sqlite_snapshot,
            source_path=saved_path,
            original_filename=safe_name,
            database_url=settings.sync_database_url,
            adapter_config=adapter_config,
            workspace_name=workspace_name,
        )
    except SnapshotImportError as exc:
        # 校验失败/导入失败的快照不留在 uploads 目录
        saved_path.unlink(missing_ok=True)
        raise
    except Exception:
        saved_path.unlink(missing_ok=True)
        raise

    response.status_code = 200 if summary.get("idempotent") else 201
    return ImportSummary.model_validate(summary)


@router.post(
    "/import/xml",
    response_model=XmlImportSummary,
    status_code=201,
    summary="流式导入 ModelExchange XML",
    description=(
        "使用 lxml.etree.iterparse 以事件流方式解析 `<ModelExchange>` XML（适合 30MB~500MB+ 导出包），"
        "解析 `<Info>`、`<Meta>`（ObjTypes/ItemTypes/PartTypes/AttributeTypes，及可选 TypeAttributes/Libraries）"
        "与 `<Items>`，按批（默认 1000 个 Item）写入并更新 import_jobs 进度。\n\n"
        "- 仅含 `<Binary>` 而无可用 `<Plain>` 的 Item 一律标记 `desc_format='rvf_binary'`、`desc_plain=NULL`，"
        "原始 base64 负载落盘到 `DATA_DIR/rvf/<workspace_id>/` 并写入导入告警（绝不用空字符串冒充已解析）；\n"
        "- 原始 `<ExportConfig>`/`<ExportDate>`/`<ExportedItem>` 等元数据保留在 `workspaces.metadata_json`；\n"
        "- 同一文件（SHA-256 相同）重复导入返回 200 与 `idempotent=true` 提示；新导入返回 201。"
    ),
    responses={
        200: {"model": XmlImportSummary, "description": "命中幂等，未重复写入"},
        400: {"description": "非法扩展名 / 畸形 XML / 根节点或元模型校验失败"},
        413: {"description": "上传文件超过大小限制"},
    },
)
async def import_xml(
    response: Response,
    file: UploadFile = File(..., description="ModelExchange XML 文件（.xml）"),
    workspace_name: str | None = Form(default=None, description="可选覆盖 workspace 名称"),
    mode: str = Form(default="sync", description="sync（默认，同步返回摘要）或 async（返回 job_id，用 SSE 订阅进度）"),
) -> XmlImportSummary | JSONResponse:
    settings = get_settings()
    safe_name = _validate_filename(file.filename, ALLOWED_XML_EXTENSIONS)
    saved_path = await _save_upload(file, settings, safe_name)
    if mode == "async":
        job_id = uuid.uuid4()
        factory = get_session_factory()
        async with factory() as db:
            db.add(
                ImportJob(
                    id=job_id,
                    source_type=SourceType.XML,
                    filename=safe_name,
                    status=ImportJobStatus.PENDING,
                    progress=0,
                    started_at=datetime_now_utc(),
                )
            )
            await db.commit()
        import threading

        threading.Thread(
            target=_run_async_import,
            args=("xml", saved_path, safe_name, settings.sync_database_url, job_id, settings.data_dir, workspace_name),
            daemon=True,
        ).start()
        return JSONResponse(
            status_code=202,
            content={
                "job_id": str(job_id),
                "status": "pending",
                "mode": "async",
                "filename": safe_name,
                "events_url": f"{settings.api_v1_prefix}/import-jobs/{job_id}/events",
            },
        )
    try:
        summary = await run_in_threadpool(
            import_model_exchange_xml,
            source_path=saved_path,
            original_filename=safe_name,
            database_url=settings.sync_database_url,
            workspace_name=workspace_name,
            rvf_store_dir=Path(settings.data_dir) / "rvf",
        )
    except XmlImportError:
        # 校验失败/导入失败的 XML 不留在 uploads 目录
        saved_path.unlink(missing_ok=True)
        raise
    except Exception:
        saved_path.unlink(missing_ok=True)
        raise

    response.status_code = 200 if summary.get("idempotent") else 201
    return XmlImportSummary.model_validate(summary)


# --------------------------------------------------------------------------- #
# Workspace 管理（TASK-008）：列表 / 详情 / 删除
# --------------------------------------------------------------------------- #

_COUNT_MODELS: tuple[tuple[str, type], ...] = (
    ("items", Item),
    ("parts", Part),
    ("libraries", Library),
    ("item_types", MetaItemType),
    ("part_types", MetaPartType),
    ("attribute_types", MetaAttributeType),
    ("role_mappings", RoleMapping),
    ("import_jobs", ImportJob),
)

_WS_404 = {404: {"description": "workspace 不存在（workspace_not_found）"}}


def _empty_counts() -> WorkspaceCounts:
    return WorkspaceCounts(**{key: 0 for key, _ in _COUNT_MODELS})


async def _load_counts(
    session: AsyncSession, workspace_ids: list[UUID]
) -> dict[UUID, WorkspaceCounts]:
    """按 workspace 分组统计各表对象数（一次查询一张表）。"""
    if not workspace_ids:
        return {}
    raw: dict[UUID, dict[str, int]] = {
        wid: {key: 0 for key, _ in _COUNT_MODELS} for wid in workspace_ids
    }
    for key, model in _COUNT_MODELS:
        rows = (
            await session.execute(
                select(model.workspace_id, func.count())
                .where(model.workspace_id.in_(workspace_ids))
                .group_by(model.workspace_id)
            )
        ).all()
        for wid, count in rows:
            if wid in raw:
                raw[wid][key] = int(count)
    return {wid: WorkspaceCounts(**values) for wid, values in raw.items()}


def _to_summary(workspace: Workspace, counts: WorkspaceCounts) -> WorkspaceSummary:
    return WorkspaceSummary(
        id=workspace.id,
        name=workspace.name,
        source_type=workspace.source_type.value
        if hasattr(workspace.source_type, "value")
        else str(workspace.source_type),
        schema_version=workspace.schema_version,
        created_at=workspace.created_at,
        counts=counts,
    )


async def _load_distributions(
    session: AsyncSession, workspace_id: UUID
) -> tuple[list[TypeCount], list[TypeCount], DescFormatCounts]:
    """按 ItemType / PartType 分组计数（含 0 项）与描述格式分布。"""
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
    desc_counts = {member.value: 0 for member in DescFormat}
    for key, count in (
        await session.execute(
            select(Item.desc_format, func.count())
            .where(Item.workspace_id == workspace_id)
            .group_by(Item.desc_format)
        )
    ).all():
        desc_counts[key.value if hasattr(key, "value") else str(key)] = int(count)

    items_by_type = sorted(
        (
            TypeCount(sid=it.sid, name=it.name, count=item_counts.get(it.sid, 0))
            for it in item_types
        ),
        key=lambda x: (-x.count, x.sid),
    )
    parts_by_type = sorted(
        (
            TypeCount(sid=pt.sid, name=pt.name, count=part_counts.get(pt.sid, 0))
            for pt in part_types
        ),
        key=lambda x: (-x.count, x.sid),
    )
    return items_by_type, parts_by_type, DescFormatCounts(**desc_counts)


async def _delete_workspace_rows(session: AsyncSession, workspace_id: UUID) -> dict[str, int]:
    """显式按依赖顺序删除 workspace 的全部关联行（不依赖 SQLite 是否开启外键级联）。"""
    deleted: dict[str, int] = {}

    async def _delete_rows(label: str, stmt) -> None:
        result = await session.execute(stmt)
        deleted[label] = int(result.rowcount) if result.rowcount and result.rowcount > 0 else 0

    item_ids = select(Item.id).where(Item.workspace_id == workspace_id)
    part_ids = select(Part.id).where(Part.workspace_id == workspace_id)
    issue_ids = select(Issue.id).where(Issue.workspace_id == workspace_id)
    library_ids = select(Library.id).where(Library.workspace_id == workspace_id)
    group_ids = select(Group.id).where(Group.workspace_id == workspace_id)
    run_ids = select(ConsistencyRun.id).where(ConsistencyRun.workspace_id == workspace_id)

    await _delete_rows(
        "consistency_findings",
        delete(ConsistencyFinding).where(ConsistencyFinding.run_id.in_(run_ids)),
    )
    await _delete_rows(
        "consistency_runs",
        delete(ConsistencyRun).where(ConsistencyRun.workspace_id == workspace_id),
    )
    await _delete_rows(
        "issue_refs",
        delete(IssueRef).where(
            IssueRef.issue_id.in_(issue_ids)
            | IssueRef.item_id.in_(item_ids)
            | IssueRef.part_id.in_(part_ids)
        ),
    )
    await _delete_rows("issues", delete(Issue).where(Issue.workspace_id == workspace_id))
    await _delete_rows(
        "view_configs", delete(ViewConfig).where(ViewConfig.workspace_id == workspace_id)
    )
    await _delete_rows(
        "audit_logs", delete(AuditLog).where(AuditLog.workspace_id == workspace_id)
    )
    await _delete_rows(
        "library_acls",
        delete(LibraryAcl).where(LibraryAcl.library_id.in_(library_ids)),
    )
    await _delete_rows(
        "group_members",
        delete(GroupMember).where(GroupMember.group_id.in_(group_ids)),
    )
    await _delete_rows("groups", delete(Group).where(Group.workspace_id == workspace_id))
    await _delete_rows(
        "import_jobs", delete(ImportJob).where(ImportJob.workspace_id == workspace_id)
    )
    await _delete_rows("parts", delete(Part).where(Part.workspace_id == workspace_id))
    await _delete_rows("items", delete(Item).where(Item.workspace_id == workspace_id))
    await _delete_rows(
        "libraries", delete(Library).where(Library.workspace_id == workspace_id)
    )
    await _delete_rows(
        "role_mappings", delete(RoleMapping).where(RoleMapping.workspace_id == workspace_id)
    )
    await _delete_rows(
        "meta_type_attributes",
        delete(MetaTypeAttribute).where(MetaTypeAttribute.workspace_id == workspace_id),
    )
    await _delete_rows(
        "meta_part_types",
        delete(MetaPartType).where(MetaPartType.workspace_id == workspace_id),
    )
    await _delete_rows(
        "meta_item_types",
        delete(MetaItemType).where(MetaItemType.workspace_id == workspace_id),
    )
    await _delete_rows(
        "meta_attribute_types",
        delete(MetaAttributeType).where(MetaAttributeType.workspace_id == workspace_id),
    )
    await _delete_rows(
        "meta_obj_types", delete(MetaObjType).where(MetaObjType.workspace_id == workspace_id)
    )
    await _delete_rows(
        "workspaces", delete(Workspace).where(Workspace.id == workspace_id)
    )
    return deleted


def _remove_rvf_store(workspace_id: UUID) -> int:
    """清理 data/rvf/<workspace_id>/ 下的 RVF 落盘文件，返回删除文件数。"""
    rvf_root = Path(get_settings().data_dir) / "rvf"
    target = rvf_root / str(workspace_id)
    if not target.is_dir():
        return 0
    root_resolved = rvf_root.resolve()
    target_resolved = target.resolve()
    if target_resolved == root_resolved or not target_resolved.is_relative_to(root_resolved):
        return 0
    removed = sum(1 for path in target_resolved.rglob("*") if path.is_file())
    shutil.rmtree(target_resolved)
    return removed


@router.get(
    "",
    response_model=WorkspaceListResponse,
    summary="列出 Workspace",
    description="返回 workspace 列表及各表对象计数，支持按来源类型过滤与 limit/offset 分页。",
)
async def list_workspaces(
    limit: int = Query(default=50, ge=1, le=200, description="每页条数"),
    offset: int = Query(default=0, ge=0, description="起始偏移"),
    source_type: SourceType | None = Query(default=None, description="按来源类型过滤"),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceListResponse:
    filters = []
    if source_type is not None:
        filters.append(Workspace.source_type == source_type)
    total = int(
        await session.scalar(select(func.count()).select_from(Workspace).where(*filters)) or 0
    )
    workspaces = list(
        (
            await session.scalars(
                select(Workspace)
                .where(*filters)
                .order_by(Workspace.created_at.desc(), Workspace.name.asc(), Workspace.id.asc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    counts = await _load_counts(session, [ws.id for ws in workspaces])
    return WorkspaceListResponse(
        items=[_to_summary(ws, counts.get(ws.id, _empty_counts())) for ws in workspaces],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{workspace_id}",
    response_model=WorkspaceDetail,
    summary="Workspace 详情",
    description="返回单个 workspace 的导入元数据、对象计数、类型分布与描述格式分布。",
    responses=_WS_404,
)
async def get_workspace(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> WorkspaceDetail:
    workspace = await get_workspace_or_404(session, workspace_id)
    counts = (await _load_counts(session, [workspace.id])).get(workspace.id, _empty_counts())
    items_by_type, parts_by_type, desc_format_counts = await _load_distributions(
        session, workspace.id
    )
    summary = _to_summary(workspace, counts)
    metadata = workspace.metadata_json if isinstance(workspace.metadata_json, dict) else {}
    return WorkspaceDetail(
        **summary.model_dump(),
        metadata_json=metadata,
        items_by_type=items_by_type,
        parts_by_type=parts_by_type,
        desc_format_counts=desc_format_counts,
    )


@router.delete(
    "/{workspace_id}",
    response_model=WorkspaceDeleteResponse,
    summary="删除 Workspace 及其全部数据",
    description=(
        "按依赖顺序删除该 workspace 的实例数据、元模型、角色映射、导入任务与治理数据"
        "（不影响其他 workspace，也不影响 workspace_id 为空的失败导入记录），"
        "并清理 `DATA_DIR/rvf/<workspace_id>/` 下的 RVF 落盘文件。"
    ),
    responses=_WS_404,
)
async def delete_workspace(
    workspace_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> WorkspaceDeleteResponse:
    await get_workspace_or_404(session, workspace_id)
    try:
        deleted_rows = await _delete_workspace_rows(session, workspace_id)
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    rvf_files_removed = _remove_rvf_store(workspace_id)
    return WorkspaceDeleteResponse(
        workspace_id=workspace_id,
        deleted=True,
        deleted_rows=deleted_rows,
        rvf_files_removed=rvf_files_removed,
    )
