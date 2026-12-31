"""Workspace 与快照导入接口：SQLite（TASK-006）与 ModelExchange XML（TASK-007）。"""
from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, Response, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.schemas.imports import ImportSummary, XmlImportSummary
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
) -> ImportSummary:
    settings = get_settings()
    safe_name = _validate_filename(file.filename)
    adapter_config = _parse_adapter_config(adapter)

    saved_path = await _save_upload(file, settings, safe_name)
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
) -> XmlImportSummary:
    settings = get_settings()
    safe_name = _validate_filename(file.filename, ALLOWED_XML_EXTENSIONS)
    saved_path = await _save_upload(file, settings, safe_name)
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
