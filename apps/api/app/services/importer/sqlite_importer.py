"""SQLite 快照只读导入器与 Schema 探测（TASK-006）。

核心约束：
- 源文件始终以 ``file:...?mode=ro`` URI 只读打开，并额外设置 ``PRAGMA query_only=ON``；
- 写入目标库时按 ``chunk_size``（默认 1000）分批提交，每个 chunk 同步更新 ``import_jobs.progress``；
- 重复导入同一快照（SHA-256 + Adapter 指纹相同）时不再写入数据，返回已有 workspace 并附带幂等提示；
- 导入结果包含各表导入行数、未映射列/表、悬空边统计、耗时与完整 Schema 探测结果。
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from sqlalchemy import create_engine, delete, event, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import AppError
from app.models import (
    ImportJob,
    ImportJobStatus,
    Item,
    Library,
    MetaAttributeType,
    MetaItemType,
    MetaObjType,
    MetaPartType,
    MetaTypeAttribute,
    Part,
    RoleMapping,
    SourceType,
    Workspace,
)
from app.models.enums import AttributeDataType, BindingKind, DescFormat, VersionStatus

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = frozenset({".sqlite", ".sqlite3", ".db"})
CHUNK_SIZE = 1000
SQLITE_HEADER = b"SQLite format 3\x00"
MAX_DANGLING_SAMPLES = 20
MAX_IDENT_LENGTH = 128

# 逻辑表（与 ORM 对应）及其默认源表/源列映射
LOGICAL_TABLES: tuple[str, ...] = (
    "workspaces",
    "meta_obj_types",
    "meta_item_types",
    "meta_part_types",
    "meta_attribute_types",
    "meta_type_attributes",
    "role_mappings",
    "libraries",
    "items",
    "parts",
)
REQUIRED_SOURCE_TABLES: tuple[str, ...] = (
    "meta_obj_types",
    "meta_item_types",
    "meta_part_types",
    "items",
    "parts",
)
# 依赖顺序（workspaces 单独处理；其它按外键拓扑排序）
TABLE_PROCESS_ORDER: tuple[str, ...] = (
    "meta_obj_types",
    "meta_item_types",
    "meta_part_types",
    "meta_attribute_types",
    "meta_type_attributes",
    "role_mappings",
    "libraries",
    "items",
    "parts",
)

DEFAULT_TABLE_MAP: dict[str, str] = {name: name for name in LOGICAL_TABLES}

DEFAULT_COLUMN_MAP: dict[str, dict[str, str]] = {
    "workspaces": {
        "name": "name",
        "source_type": "source_type",
        "schema_version": "schema_version",
        "metadata_json": "metadata_json",
    },
    "meta_obj_types": {"sid": "sid", "name": "name", "description": "description"},
    "meta_item_types": {
        "sid": "sid",
        "name": "name",
        "parent_sid": "parent_sid",
        "abstract": "abstract",
        "default_view_id": "default_view_id",
        "icon": "icon",
        "description_plain": "description_plain",
    },
    "meta_part_types": {
        "sid": "sid",
        "name": "name",
        "owner_item_type_sid": "owner_item_type_sid",
        "def_obj_type_sid": "def_obj_type_sid",
        "multiplicity": "multiplicity",
        "is_reference": "is_reference",
        "description_plain": "description_plain",
    },
    "meta_attribute_types": {
        "sid": "sid",
        "name": "name",
        "data_type": "data_type",
        "enum_values": "enum_values",
        "default_value": "default_value",
        "is_multivalue": "is_multivalue",
        "unit": "unit",
        "description_plain": "description_plain",
    },
    "meta_type_attributes": {
        "bind_type": "bind_type",
        "owner_type_sid": "owner_type_sid",
        "attribute_type_sid": "attribute_type_sid",
        "is_required": "is_required",
        "is_primary": "is_primary",
        "sort_order": "sort_order",
    },
    "role_mappings": {
        "logical_role": "logical_role",
        "target_sid": "target_sid",
        "description": "description",
    },
    "libraries": {
        "id": "id",
        "parent_id": "parent_id",
        "name": "name",
        "inherit_acl": "inherit_acl",
        "description": "description",
    },
    "items": {
        "id": "id",
        "external_xid": "external_xid",
        "lineage_id": "lineage_id",
        "item_type_sid": "item_type_sid",
        "library_id": "library_id",
        "name": "name",
        "version_label": "version_label",
        "version_num": "version_num",
        "is_latest": "is_latest",
        "status": "status",
        "is_frozen": "is_frozen",
        "attributes": "attributes",
        "desc_format": "desc_format",
        "desc_plain": "desc_plain",
        "desc_raw_ref": "desc_raw_ref",
        "owner_user_id": "owner_user_id",
        "created_by": "created_by",
    },
    "parts": {
        "id": "id",
        "external_xid": "external_xid",
        "part_type_sid": "part_type_sid",
        "owner_item_id": "owner_item_id",
        "def_item_id": "def_item_id",
        "part_name": "part_name",
        "sort_order": "sort_order",
        "attributes": "attributes",
    },
}

REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "workspaces": (),
    "meta_obj_types": ("sid", "name"),
    "meta_item_types": ("sid", "name"),
    "meta_part_types": ("sid", "name", "owner_item_type_sid", "def_obj_type_sid"),
    "meta_attribute_types": ("sid", "name", "data_type"),
    "meta_type_attributes": ("bind_type", "owner_type_sid", "attribute_type_sid"),
    "role_mappings": ("logical_role", "target_sid"),
    "libraries": ("id", "name"),
    "items": ("external_xid", "item_type_sid"),
    "parts": ("part_type_sid", "owner_item_id"),
}

MODEL_BY_TABLE: dict[str, Any] = {
    "meta_obj_types": MetaObjType,
    "meta_item_types": MetaItemType,
    "meta_part_types": MetaPartType,
    "meta_attribute_types": MetaAttributeType,
    "meta_type_attributes": MetaTypeAttribute,
    "role_mappings": RoleMapping,
    "libraries": Library,
    "items": Item,
    "parts": Part,
}

# 标准系统列：由目标库自动生成或用于多 workspace 隔离，不计入“未映射列”
SYSTEM_IGNORED_COLUMNS = frozenset({"workspace_id", "created_at", "updated_at", "id"})


class SnapshotImportError(AppError):
    """快照导入相关错误（统一走 AppError 错误响应格式）。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Any | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)


@dataclass(frozen=True)
class SnapshotAdapter:
    """可配置的快照 Adapter：逻辑表/列 → 源库表/列 的映射。"""

    tables: Mapping[str, str]
    columns: Mapping[str, Mapping[str, str]]

    @classmethod
    def default(cls) -> "SnapshotAdapter":
        return cls(
            tables=dict(DEFAULT_TABLE_MAP),
            columns={table: dict(cols) for table, cols in DEFAULT_COLUMN_MAP.items()},
        )

    @classmethod
    def from_config(cls, config: Mapping[str, Any] | None) -> "SnapshotAdapter":
        if config is None:
            return cls.default()
        if not isinstance(config, Mapping):
            raise SnapshotImportError(
                "invalid_adapter_config", "adapter config must be a JSON object.", 400
            )
        allowed_keys = {"tables", "columns"}
        unknown_keys = sorted(set(config) - allowed_keys)
        if unknown_keys:
            raise SnapshotImportError(
                "invalid_adapter_config",
                f"Unsupported adapter config keys: {', '.join(unknown_keys)}.",
                400,
                details={"allowed_keys": sorted(allowed_keys)},
            )

        adapter = cls.default()
        tables = dict(adapter.tables)
        table_overrides = config.get("tables") or {}
        if not isinstance(table_overrides, Mapping):
            raise SnapshotImportError(
                "invalid_adapter_config", "adapter.tables must be an object.", 400
            )
        for logical, source in table_overrides.items():
            if logical not in DEFAULT_TABLE_MAP:
                raise SnapshotImportError(
                    "invalid_adapter_config",
                    f"Unknown logical table in adapter.tables: {logical!r}.",
                    400,
                    details={"known_tables": list(LOGICAL_TABLES)},
                )
            if not isinstance(source, str) or not source.strip():
                raise SnapshotImportError(
                    "invalid_adapter_config",
                    f"adapter.tables[{logical!r}] must be a non-empty string.",
                    400,
                )
            tables[logical] = source.strip()

        columns = {table: dict(cols) for table, cols in adapter.columns.items()}
        column_overrides = config.get("columns") or {}
        if not isinstance(column_overrides, Mapping):
            raise SnapshotImportError(
                "invalid_adapter_config", "adapter.columns must be an object.", 400
            )
        for logical, overrides in column_overrides.items():
            if logical not in DEFAULT_COLUMN_MAP:
                raise SnapshotImportError(
                    "invalid_adapter_config",
                    f"Unknown logical table in adapter.columns: {logical!r}.",
                    400,
                    details={"known_tables": list(LOGICAL_TABLES)},
                )
            if not isinstance(overrides, Mapping):
                raise SnapshotImportError(
                    "invalid_adapter_config",
                    f"adapter.columns[{logical!r}] must be an object.",
                    400,
                )
            for logical_col, source_col in overrides.items():
                if logical_col not in columns[logical]:
                    raise SnapshotImportError(
                        "invalid_adapter_config",
                        f"Unknown logical column {logical_col!r} for table {logical!r}.",
                        400,
                        details={"known_columns": sorted(columns[logical])},
                    )
                if not isinstance(source_col, str) or not source_col.strip():
                    raise SnapshotImportError(
                        "invalid_adapter_config",
                        f"adapter.columns[{logical!r}][{logical_col!r}] must be a non-empty string.",
                        400,
                    )
                columns[logical][logical_col] = source_col.strip()

        return cls(tables=tables, columns=columns)

    def fingerprint(self) -> str:
        payload = json.dumps(
            {"tables": dict(self.tables), "columns": {k: dict(v) for k, v in self.columns.items()}},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "tables": {k: self.tables[k] for k in sorted(self.tables)},
            "columns": {t: {c: self.columns[t][c] for c in sorted(self.columns[t])} for t in sorted(self.columns)},
        }


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _quote_ident(name: str) -> str:
    """SQLite 标识符引用（双引号转义）。"""
    return '"' + name.replace('"', '""') + '"'


def _check_sqlite_header(path: Path) -> None:
    try:
        with path.open("rb") as handle:
            header = handle.read(len(SQLITE_HEADER))
    except OSError as exc:
        raise SnapshotImportError(
            "file_not_found", f"Snapshot file cannot be read: {exc}", 400
        ) from exc
    if header != SQLITE_HEADER:
        raise SnapshotImportError(
            "corrupt_sqlite_file",
            "File is not a valid SQLite database (invalid file header).",
            400,
            details={"reason": "invalid_header"},
        )


def connect_readonly(path: Path) -> sqlite3.Connection:
    """以 URI ``mode=ro`` 只读打开 SQLite 快照，并再次启用 query_only。"""
    uri = f"{path.resolve().as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.execute("PRAGMA query_only = ON")
        return conn
    except sqlite3.DatabaseError as exc:
        raise SnapshotImportError(
            "corrupt_sqlite_file",
            f"Unable to open SQLite snapshot in read-only mode: {exc}",
            400,
            details={"reason": "open_failed"},
        ) from exc


def probe_sqlite_snapshot(path: Path) -> dict[str, Any]:
    """探测 SQLite 快照：表、列、行数、外键、文件大小与 SHA-256。"""
    path = Path(path)
    if not path.is_file():
        raise SnapshotImportError(
            "file_not_found", "Snapshot file does not exist or is not a regular file.", 400
        )
    _check_sqlite_header(path)
    sha256 = _sha256_file(path)
    size_bytes = path.stat().st_size

    conn = connect_readonly(path)
    try:
        try:
            conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            table_names = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            tables: list[dict[str, Any]] = []
            total_rows = 0
            foreign_key_count = 0
            for name in table_names:
                quoted = _quote_ident(name)
                columns = [
                    row[1] for row in conn.execute(f"PRAGMA table_info({quoted})").fetchall()
                ]
                fks: list[dict[str, str]] = []
                for row in conn.execute(f"PRAGMA foreign_key_list({quoted})").fetchall():
                    # (id, seq, table, from, to, on_update, on_delete, match)
                    fks.append(
                        {
                            "from_column": row[3],
                            "target_table": row[2],
                            "target_column": row[4],
                        }
                    )
                row_count = int(conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0])
                total_rows += row_count
                foreign_key_count += len(fks)
                tables.append(
                    {
                        "name": name,
                        "row_count": row_count,
                        "columns": columns,
                        "foreign_keys": fks,
                    }
                )
        except sqlite3.DatabaseError as exc:
            raise SnapshotImportError(
                "corrupt_sqlite_file",
                f"SQLite snapshot is corrupted or unreadable: {exc}",
                400,
                details={"reason": "read_failed"},
            ) from exc
    finally:
        conn.close()

    return {
        "sha256": sha256,
        "size_bytes": size_bytes,
        "table_count": len(tables),
        "total_rows": total_rows,
        "foreign_key_count": foreign_key_count,
        "tables": tables,
    }


# ---------------------------------------------------------------------------
# 值转换工具与源数据读取
# ---------------------------------------------------------------------------
def _invalid_value(logical: str, field_name: str, value: Any) -> SnapshotImportError:
    preview = repr(value)
    if len(preview) > 120:
        preview = preview[:117] + "..."
    return SnapshotImportError(
        "invalid_source_value",
        f"Invalid value for {logical}.{field_name}: {preview}",
        400,
        details={"table": logical, "column": field_name, "value_preview": preview},
    )


def _as_str(value: Any, default: str | None = None) -> str | None:
    if value is None:
        return default
    text = str(value)
    return text if text != "" else default


def _as_int(value: Any, default: int, logical: str, field_name: str) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise _invalid_value(logical, field_name, value) from exc


def _as_bool(value: Any, default: bool, logical: str, field_name: str) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "t", "yes", "y"}:
        return True
    if text in {"0", "false", "f", "no", "n"}:
        return False
    raise _invalid_value(logical, field_name, value)


def _parse_json_value(value: Any, default: Any, logical: str, field_name: str) -> Any:
    if value is None or value == "":
        return copy.deepcopy(default)
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError) as exc:
        raise _invalid_value(logical, field_name, value) from exc


def _parse_uuid_or_none(value: Any) -> uuid.UUID | None:
    if value is None or value == "":
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError):
        return None


def _det_id(workspace_id: uuid.UUID, kind: str, key: str) -> uuid.UUID:
    """目标库内稳定且按 workspace 隔离的新主键。"""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"webtest.import:{workspace_id}:{kind}:{key}")


def _select_sql(adapter: SnapshotAdapter, logical: str, source_columns: Iterable[str]) -> tuple[str, list[str]]:
    available = set(source_columns)
    selected: list[str] = []
    for logical_col, source_col in adapter.columns[logical].items():
        if source_col in available:
            selected.append(logical_col)
    # 只选实际存在的列，别名统一为逻辑列名
    exprs = [
        f"{_quote_ident(adapter.columns[logical][logical_col])} AS {_quote_ident(logical_col)}"
        for logical_col in selected
    ]
    if not exprs:
        raise SnapshotImportError(
            "missing_columns",
            f"Source table for {logical!r} does not contain any mapped column.",
            400,
            details={"logical_table": logical, "source_table": adapter.tables[logical]},
        )
    sql = f"SELECT {', '.join(exprs)} FROM {_quote_ident(adapter.tables[logical])}"
    return sql, selected


@dataclass
class _ImportContext:
    workspace_id: uuid.UUID
    library_source_ids: set[str] = field(default_factory=set)
    item_source_ids: set[str] = field(default_factory=set)
    item_ext_by_source_id: dict[str, str] = field(default_factory=dict)
    seen_part_keys: set[str] = field(default_factory=set)
    part_row_seq: int = 0
    dangling_count: int = 0
    dangling_samples: list[dict[str, Any]] = field(default_factory=list)
    dangling_library_refs: int = 0
    rvf_empty_plain_normalized: int = 0
    item_type_parent_links: list[tuple[uuid.UUID, str]] = field(default_factory=list)
    library_parent_links: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def warn_once(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def add_dangling(self, *, reason: str, owner_source_id: str | None, def_source_id: str | None, part_external_xid: str | None) -> None:
        self.dangling_count += 1
        if len(self.dangling_samples) < MAX_DANGLING_SAMPLES:
            self.dangling_samples.append(
                {
                    "part_external_xid": part_external_xid,
                    "owner_external_xid": self.item_ext_by_source_id.get(owner_source_id or ""),
                    "def_external_xid": self.item_ext_by_source_id.get(def_source_id or ""),
                    "reason": reason,
                }
            )


def _transform_meta_obj_types(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        sid = _as_str(row.get("sid"))
        if sid is None:
            raise _invalid_value("meta_obj_types", "sid", row.get("sid"))
        out.append(
            {
                "id": _det_id(ctx.workspace_id, "meta_obj_types", sid),
                "workspace_id": ctx.workspace_id,
                "sid": sid,
                "name": _as_str(row.get("name")) or sid,
                "description": _as_str(row.get("description")),
            }
        )
    return out


def _transform_meta_item_types(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        sid = _as_str(row.get("sid"))
        if sid is None:
            raise _invalid_value("meta_item_types", "sid", row.get("sid"))
        item_type_id = _det_id(ctx.workspace_id, "meta_item_types", sid)
        parent_sid = _as_str(row.get("parent_sid"))
        if parent_sid is not None:
            # 先插入后统一回填，避免父类型排在子类型之后时触发自引用外键失败
            ctx.item_type_parent_links.append((item_type_id, parent_sid))
        out.append(
            {
                "id": item_type_id,
                "workspace_id": ctx.workspace_id,
                "sid": sid,
                "name": _as_str(row.get("name")) or sid,
                "parent_sid": None,
                "abstract": _as_bool(row.get("abstract"), False, "meta_item_types", "abstract"),
                "default_view_id": _parse_uuid_or_none(row.get("default_view_id")),
                "icon": _as_str(row.get("icon")),
                "description_plain": _as_str(row.get("description_plain")),
            }
        )
    return out


def _transform_meta_part_types(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        sid = _as_str(row.get("sid"))
        if sid is None:
            raise _invalid_value("meta_part_types", "sid", row.get("sid"))
        out.append(
            {
                "id": _det_id(ctx.workspace_id, "meta_part_types", sid),
                "workspace_id": ctx.workspace_id,
                "sid": sid,
                "name": _as_str(row.get("name")) or sid,
                "owner_item_type_sid": _as_str(row.get("owner_item_type_sid"), ""),
                "def_obj_type_sid": _as_str(row.get("def_obj_type_sid"), ""),
                "multiplicity": _as_str(row.get("multiplicity")) or "0..*",
                "is_reference": _as_bool(row.get("is_reference"), False, "meta_part_types", "is_reference"),
                "description_plain": _as_str(row.get("description_plain")),
            }
        )
    return out


def _transform_meta_attribute_types(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    allowed_dtypes = {m.value for m in AttributeDataType}
    for row in rows:
        sid = _as_str(row.get("sid"))
        if sid is None:
            raise _invalid_value("meta_attribute_types", "sid", row.get("sid"))
        raw_dtype = _as_str(row.get("data_type")) or AttributeDataType.STRING.value
        if raw_dtype not in allowed_dtypes:
            raise _invalid_value("meta_attribute_types", "data_type", raw_dtype)
        enum_values = _parse_json_value(row.get("enum_values"), None, "meta_attribute_types", "enum_values")
        if enum_values is not None and not isinstance(enum_values, list):
            raise _invalid_value("meta_attribute_types", "enum_values", row.get("enum_values"))
        out.append(
            {
                "id": _det_id(ctx.workspace_id, "meta_attribute_types", sid),
                "workspace_id": ctx.workspace_id,
                "sid": sid,
                "name": _as_str(row.get("name")) or sid,
                "data_type": raw_dtype,
                "enum_values": enum_values,
                "default_value": _parse_json_value(row.get("default_value"), None, "meta_attribute_types", "default_value"),
                "is_multivalue": _as_bool(row.get("is_multivalue"), False, "meta_attribute_types", "is_multivalue"),
                "unit": _as_str(row.get("unit")),
                "description_plain": _as_str(row.get("description_plain")),
            }
        )
    return out


def _transform_meta_type_attributes(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    allowed_bind = {m.value for m in BindingKind}
    for row in rows:
        bind_type = _as_str(row.get("bind_type"))
        owner = _as_str(row.get("owner_type_sid"))
        attr_sid = _as_str(row.get("attribute_type_sid"))
        if bind_type not in allowed_bind:
            raise _invalid_value("meta_type_attributes", "bind_type", bind_type)
        if owner is None or attr_sid is None:
            raise _invalid_value("meta_type_attributes", "owner_type_sid/attribute_type_sid", [owner, attr_sid])
        out.append(
            {
                "id": _det_id(ctx.workspace_id, "meta_type_attributes", f"{bind_type}:{owner}:{attr_sid}"),
                "workspace_id": ctx.workspace_id,
                "bind_type": bind_type,
                "owner_type_sid": owner,
                "attribute_type_sid": attr_sid,
                "is_required": _as_bool(row.get("is_required"), False, "meta_type_attributes", "is_required"),
                "is_primary": _as_bool(row.get("is_primary"), False, "meta_type_attributes", "is_primary"),
                "sort_order": _as_int(row.get("sort_order"), 0, "meta_type_attributes", "sort_order"),
            }
        )
    return out


def _transform_role_mappings(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        logical_role = _as_str(row.get("logical_role"))
        target_sid = _as_str(row.get("target_sid"))
        if logical_role is None or target_sid is None:
            raise _invalid_value("role_mappings", "logical_role/target_sid", [logical_role, target_sid])
        out.append(
            {
                "id": _det_id(ctx.workspace_id, "role_mappings", logical_role),
                "workspace_id": ctx.workspace_id,
                "logical_role": logical_role,
                "target_sid": target_sid,
                "description": _as_str(row.get("description")),
            }
        )
    return out


def _transform_libraries(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        source_id = _as_str(row.get("id"))
        name = _as_str(row.get("name"))
        if source_id is None or name is None:
            raise _invalid_value("libraries", "id/name", [source_id, name])
        library_id = _det_id(ctx.workspace_id, "libraries", source_id)
        parent_source_id = _as_str(row.get("parent_id"))
        if parent_source_id is not None and parent_source_id in ctx.library_source_ids:
            ctx.library_parent_links.append(
                (library_id, _det_id(ctx.workspace_id, "libraries", parent_source_id))
            )
        out.append(
            {
                "id": library_id,
                "workspace_id": ctx.workspace_id,
                "parent_id": None,
                "name": name,
                "inherit_acl": _as_bool(row.get("inherit_acl"), True, "libraries", "inherit_acl"),
                "description": _as_str(row.get("description")),
            }
        )
    return out


def _transform_items(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        external_xid = _as_str(row.get("external_xid"))
        item_type_sid = _as_str(row.get("item_type_sid"))
        if external_xid is None or item_type_sid is None:
            raise _invalid_value("items", "external_xid/item_type_sid", [external_xid, item_type_sid])
        source_id = _as_str(row.get("id")) or external_xid
        if source_id in ctx.item_source_ids:
            raise SnapshotImportError(
                "duplicate_source_key",
                f"Duplicate item identifier in snapshot: {source_id}",
                400,
                details={"table": "items", "key": source_id},
            )
        ctx.item_source_ids.add(source_id)
        ctx.item_ext_by_source_id[source_id] = external_xid

        lineage_key = _as_str(row.get("lineage_id")) or external_xid
        lineage_id = _det_id(ctx.workspace_id, "lineage", lineage_key)

        library_id: uuid.UUID | None = None
        raw_library = _as_str(row.get("library_id"))
        if raw_library is not None:
            if raw_library in ctx.library_source_ids:
                library_id = _det_id(ctx.workspace_id, "libraries", raw_library)
            else:
                ctx.dangling_library_refs += 1

        version_num = _as_int(row.get("version_num"), 1, "items", "version_num")
        version_label = _as_str(row.get("version_label")) or str(version_num)
        status_value = _as_str(row.get("status")) or VersionStatus.IN_WORK.value
        try:
            status = VersionStatus(status_value)
        except ValueError as exc:
            raise _invalid_value("items", "status", status_value) from exc
        is_frozen = _as_bool(
            row.get("is_frozen"), status is VersionStatus.RELEASED, "items", "is_frozen"
        )

        desc_format_value = _as_str(row.get("desc_format")) or DescFormat.NONE.value
        try:
            desc_format = DescFormat(desc_format_value)
        except ValueError as exc:
            raise _invalid_value("items", "desc_format", desc_format_value) from exc
        desc_plain = row.get("desc_plain")
        if desc_plain is not None:
            desc_plain = str(desc_plain)
            if desc_format is DescFormat.RVF_BINARY and desc_plain.strip() == "":
                # 二进制 RVF 描述没有纯文本：空字符串必须归一为 NULL，不得冒充已解析
                desc_plain = None
                ctx.rvf_empty_plain_normalized += 1

        attributes = _parse_json_value(row.get("attributes"), {}, "items", "attributes")
        if not isinstance(attributes, dict):
            raise _invalid_value("items", "attributes", row.get("attributes"))

        out.append(
            {
                "id": _det_id(ctx.workspace_id, "items", source_id),
                "workspace_id": ctx.workspace_id,
                "external_xid": external_xid,
                "lineage_id": lineage_id,
                "item_type_sid": item_type_sid,
                "library_id": library_id,
                "name": _as_str(row.get("name")) or external_xid,
                "version_label": version_label,
                "version_num": version_num,
                "is_latest": _as_bool(row.get("is_latest"), True, "items", "is_latest"),
                "status": status,
                "is_frozen": is_frozen,
                "attributes": attributes,
                "desc_format": desc_format,
                "desc_plain": desc_plain,
                "desc_raw_ref": _as_str(row.get("desc_raw_ref")),
                # users 表不在快照导入范围，归属信息置空
                "owner_user_id": None,
                "created_by": None,
            }
        )
    return out


def _transform_parts(rows: list[dict[str, Any]], ctx: _ImportContext) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        ctx.part_row_seq += 1
        part_type_sid = _as_str(row.get("part_type_sid"))
        owner_source = _as_str(row.get("owner_item_id"))
        def_source = _as_str(row.get("def_item_id"))
        external_xid = _as_str(row.get("external_xid"))
        if part_type_sid is None:
            raise _invalid_value("parts", "part_type_sid", row.get("part_type_sid"))

        source_key = _as_str(row.get("id")) or external_xid or f"row-{ctx.part_row_seq}"
        if source_key in ctx.seen_part_keys:
            raise SnapshotImportError(
                "duplicate_source_key",
                f"Duplicate part identifier in snapshot: {source_key}",
                400,
                details={"table": "parts", "key": source_key},
            )
        ctx.seen_part_keys.add(source_key)

        if owner_source is None or owner_source not in ctx.item_source_ids:
            ctx.add_dangling(
                reason="null_owner" if owner_source is None else "missing_owner",
                owner_source_id=owner_source,
                def_source_id=def_source,
                part_external_xid=external_xid,
            )
            continue

        def_item_id: uuid.UUID | None
        if def_source is None:
            def_item_id = None
            ctx.add_dangling(
                reason="null_target",
                owner_source_id=owner_source,
                def_source_id=None,
                part_external_xid=external_xid,
            )
        elif def_source not in ctx.item_source_ids:
            def_item_id = None
            ctx.add_dangling(
                reason="missing_target",
                owner_source_id=owner_source,
                def_source_id=def_source,
                part_external_xid=external_xid,
            )
        else:
            def_item_id = _det_id(ctx.workspace_id, "items", def_source)

        attributes = _parse_json_value(row.get("attributes"), {}, "parts", "attributes")
        if not isinstance(attributes, dict):
            raise _invalid_value("parts", "attributes", row.get("attributes"))

        out.append(
            {
                "id": _det_id(ctx.workspace_id, "parts", source_key),
                "workspace_id": ctx.workspace_id,
                "external_xid": external_xid,
                "part_type_sid": part_type_sid,
                "owner_item_id": _det_id(ctx.workspace_id, "items", owner_source),
                "def_item_id": def_item_id,
                "part_name": _as_str(row.get("part_name")),
                "sort_order": _as_int(row.get("sort_order"), 0, "parts", "sort_order"),
                "attributes": attributes,
            }
        )
    return out


_TRANSFORMERS: dict[str, Callable[[list[dict[str, Any]], _ImportContext], list[dict[str, Any]]]] = {
    "meta_obj_types": _transform_meta_obj_types,
    "meta_item_types": _transform_meta_item_types,
    "meta_part_types": _transform_meta_part_types,
    "meta_attribute_types": _transform_meta_attribute_types,
    "meta_type_attributes": _transform_meta_type_attributes,
    "role_mappings": _transform_role_mappings,
    "libraries": _transform_libraries,
    "items": _transform_items,
    "parts": _transform_parts,
}


# ---------------------------------------------------------------------------
# 导入主流程
# ---------------------------------------------------------------------------
def _fetch_source_workspace(
    conn: sqlite3.Connection,
    adapter: SnapshotAdapter,
    source_columns: dict[str, list[str]],
) -> dict[str, Any] | None:
    """读取源库 workspaces 表首行（若存在且已映射）。"""
    if adapter.tables["workspaces"] not in source_columns:
        return None
    sql, selected = _select_sql(adapter, "workspaces", source_columns[adapter.tables["workspaces"]])
    cur = conn.execute(sql + " LIMIT 1")
    row = cur.fetchone()
    if row is None:
        return None
    return dict(zip(selected, tuple(row)))


def _prefetch_library_ids(
    conn: sqlite3.Connection,
    adapter: SnapshotAdapter,
    source_columns: dict[str, list[str]],
) -> set[str]:
    src_table = adapter.tables["libraries"]
    if src_table not in source_columns:
        return set()
    id_source_col = adapter.columns["libraries"]["id"]
    if id_source_col not in source_columns[src_table]:
        return set()
    rows = conn.execute(f"SELECT {_quote_ident(id_source_col)} FROM {_quote_ident(src_table)}").fetchall()
    return {str(r[0]) for r in rows if r[0] is not None}


def _find_existing_import(
    session: Session, *, sha256: str, adapter_fingerprint: str
) -> Workspace | None:
    workspaces = session.scalars(
        select(Workspace).where(Workspace.source_type == SourceType.SQLITE)
    ).all()
    for ws in workspaces:
        metadata = ws.metadata_json if isinstance(ws.metadata_json, dict) else {}
        info = metadata.get("import") if isinstance(metadata.get("import"), dict) else {}
        if info.get("sha256") == sha256 and info.get("adapter_fingerprint") == adapter_fingerprint:
            return ws
    return None


def _record_idempotent_import(
    session: Session,
    *,
    existing: Workspace,
    original_filename: str,
    sha256: str,
    started_at: float,
) -> dict[str, Any]:
    hint = (
        f"Snapshot with SHA-256 {sha256[:12]}... was already imported into workspace "
        f"'{existing.name}' ({existing.id}); no duplicate rows were written."
    )
    metadata = existing.metadata_json if isinstance(existing.metadata_json, dict) else {}
    import_info = metadata.get("import") if isinstance(metadata.get("import"), dict) else {}
    stored = import_info.get("result")
    if isinstance(stored, dict):
        summary = copy.deepcopy(stored)
    else:
        summary = {
            "workspace_id": str(existing.id),
            "workspace_name": existing.name,
            "sha256": sha256,
            "source_type": "sqlite",
            "table_counts": {name: (1 if name == "workspaces" else 0) for name in LOGICAL_TABLES},
            "unmapped_columns": {},
            "unmapped_tables": [],
            "dangling_edge_count": 0,
            "dangling_edge_samples": [],
            "warnings": [],
            "probe": {},
        }
    job_id = uuid.uuid4()
    warnings = list(summary.get("warnings") or [])
    if hint not in warnings:
        warnings.append(hint)
    now = _utcnow()
    job = ImportJob(
        id=job_id,
        workspace_id=existing.id,
        source_type=SourceType.SQLITE,
        filename=original_filename,
        status=ImportJobStatus.SUCCEEDED,
        progress=100,
        warnings_json=warnings,
        started_at=now,
        finished_at=now,
    )
    summary.update(
        {
            "job_id": str(job_id),
            "workspace_id": str(existing.id),
            "workspace_name": existing.name,
            "filename": original_filename,
            "sha256": sha256,
            "source_type": "sqlite",
            "idempotent": True,
            "idempotent_hint": hint,
            "warnings": warnings,
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
        }
    )
    job.stats_json = summary
    session.add(job)
    session.commit()
    return summary


def import_sqlite_snapshot(
    *,
    source_path: Path,
    original_filename: str,
    database_url: str,
    adapter_config: Mapping[str, Any] | None = None,
    workspace_name: str | None = None,
    chunk_size: int = CHUNK_SIZE,
    progress_callback: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """将只读 SQLite 快照导入目标数据库，返回统计摘要字典。"""
    started_at = time.perf_counter()
    source_path = Path(source_path)
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    if source_path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise SnapshotImportError(
            "invalid_file_extension",
            f"Unsupported file extension: {source_path.suffix!r}.",
            400,
            details={"allowed_extensions": sorted(ALLOWED_EXTENSIONS)},
        )

    probe = probe_sqlite_snapshot(source_path)
    sha256 = probe["sha256"]
    adapter = SnapshotAdapter.from_config(adapter_config)
    adapter_fp = adapter.fingerprint()

    tables_probe = {table["name"]: table for table in probe["tables"]}
    source_columns: dict[str, list[str]] = {
        name: list(info["columns"]) for name, info in tables_probe.items()
    }
    mapped_source_tables = set(adapter.tables.values())

    # 1) 表与列完整性校验
    missing_tables = [
        logical for logical in REQUIRED_SOURCE_TABLES if adapter.tables[logical] not in source_columns
    ]
    if (
        "meta_type_attributes" in adapter.tables
        and adapter.tables["meta_type_attributes"] in source_columns
        and adapter.tables["meta_attribute_types"] not in source_columns
        and "meta_attribute_types" not in missing_tables
    ):
        missing_tables.append("meta_attribute_types")
    if missing_tables:
        raise SnapshotImportError(
            "missing_tables",
            f"Snapshot is missing required table(s): {', '.join(missing_tables)}.",
            400,
            details={
                "missing_tables": missing_tables,
                "expected_source_tables": {t: adapter.tables[t] for t in missing_tables},
                "probed_tables": sorted(source_columns),
            },
        )

    present_logical = [
        logical for logical in LOGICAL_TABLES if adapter.tables[logical] in source_columns
    ]
    missing_columns: dict[str, list[str]] = {}
    for logical in present_logical:
        src_cols = set(source_columns[adapter.tables[logical]])
        absent = [
            col
            for col in REQUIRED_COLUMNS[logical]
            if adapter.columns[logical].get(col) not in src_cols
        ]
        if absent:
            missing_columns[adapter.tables[logical]] = absent
    if missing_columns:
        raise SnapshotImportError(
            "missing_columns",
            "Snapshot is missing required column(s): "
            + "; ".join(f"{t}: {', '.join(cols)}" for t, cols in missing_columns.items()),
            400,
            details={"missing_columns": missing_columns},
        )

    unmapped_tables = sorted(name for name in source_columns if name not in mapped_source_tables)
    unmapped_columns: dict[str, list[str]] = {}
    for logical in present_logical:
        src_table = adapter.tables[logical]
        mapped_cols = {v for v in adapter.columns[logical].values()}
        extras = [
            col
            for col in source_columns[src_table]
            if col not in mapped_cols and col not in SYSTEM_IGNORED_COLUMNS
        ]
        if extras:
            unmapped_columns[src_table] = extras

    if "workspaces" in present_logical and tables_probe[adapter.tables["workspaces"]]["row_count"] > 1:
        raise SnapshotImportError(
            "multiple_workspaces_unsupported",
            "Snapshot contains more than one workspace row; only single-workspace snapshots are supported.",
            400,
            details={"workspaces_table": adapter.tables["workspaces"]},
        )

    # 2) 打开源库（只读）作进一步探测
    source_conn = connect_readonly(source_path)
    engine = None
    session: Session | None = None
    try:
        try:
            seen_workspace_ids: set[str] = set()
            for logical in present_logical:
                if logical == "workspaces":
                    continue
                src_table = adapter.tables[logical]
                if "workspace_id" not in source_columns[src_table]:
                    continue
                rows_ws = source_conn.execute(
                    f"SELECT DISTINCT {_quote_ident('workspace_id')} FROM {_quote_ident(src_table)} LIMIT 2"
                ).fetchall()
                for r in rows_ws:
                    if r[0] is not None:
                        seen_workspace_ids.add(str(r[0]))
            if len(seen_workspace_ids) > 1:
                raise SnapshotImportError(
                    "multiple_workspaces_unsupported",
                    "Snapshot rows belong to multiple workspaces; only single-workspace snapshots are supported.",
                    400,
                    details={"workspace_ids": sorted(seen_workspace_ids)[:5]},
                )
            source_ws_row = _fetch_source_workspace(source_conn, adapter, source_columns)
            library_source_ids = _prefetch_library_ids(source_conn, adapter, source_columns)
        except sqlite3.DatabaseError as exc:
            raise SnapshotImportError(
                "corrupt_sqlite_file",
                f"SQLite snapshot is corrupted or unreadable: {exc}",
                400,
                details={"reason": "read_failed"},
            ) from exc

        # 3) 打开目标库
        try:
            engine = create_engine(database_url, future=True)
            if database_url.startswith("sqlite"):
                @event.listens_for(engine, "connect")
                def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
                    cursor = dbapi_connection.cursor()
                    cursor.execute("PRAGMA foreign_keys = ON")
                    cursor.close()
            session_factory = sessionmaker(bind=engine, expire_on_commit=False)
            session = session_factory()
        except Exception as exc:  # noqa: BLE001
            raise SnapshotImportError(
                "import_failed", f"Unable to connect to target database: {exc}", 500
            ) from exc

        # 4) 幂等检测
        existing = _find_existing_import(
            session, sha256=sha256, adapter_fingerprint=adapter_fp
        )
        if existing is not None:
            return _record_idempotent_import(
                session,
                existing=existing,
                original_filename=original_filename,
                sha256=sha256,
                started_at=started_at,
            )

        # 5) 创建 workspace 与 import_job
        source_ws_name = _as_str((source_ws_row or {}).get("name"))
        source_schema_version = _as_str((source_ws_row or {}).get("schema_version"))
        chosen_name = (workspace_name or "").strip() or source_ws_name or Path(original_filename).stem or "Imported Snapshot"
        chosen_name = chosen_name[:200]
        ws_id = uuid.uuid4()
        workspace = Workspace(
            id=ws_id,
            name=chosen_name,
            source_type=SourceType.SQLITE,
            schema_version=(source_schema_version or "1")[:50],
            metadata_json={},
        )
        job_id = uuid.uuid4()
        job_started_at = _utcnow()
        job = ImportJob(
            id=job_id,
            workspace_id=ws_id,
            source_type=SourceType.SQLITE,
            filename=original_filename,
            status=ImportJobStatus.RUNNING,
            progress=0,
            started_at=job_started_at,
        )
        try:
            session.add(workspace)
            session.flush()  # 先落 workspace，import_jobs.workspace_id 外键才能通过
            session.add(job)
            session.commit()
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            logger.exception("Failed to initialize workspace/import job")
            raise SnapshotImportError(
                "import_failed",
                "Unable to initialize the target database; verify that Alembic migrations were applied.",
                500,
                details={"reason": str(exc)[:300]},
            ) from exc

        ctx = _ImportContext(workspace_id=ws_id, library_source_ids=library_source_ids)
        table_counts: dict[str, int] = {name: 0 for name in LOGICAL_TABLES}
        table_counts["workspaces"] = 1  # 本次导入新建的 workspace
        total_expected = sum(
            tables_probe[adapter.tables[logical]]["row_count"]
            for logical in TABLE_PROCESS_ORDER
            if logical in present_logical
        )
        processed_rows = 0
        current_table = ""
        last_progress = 0
        try:
            for logical in TABLE_PROCESS_ORDER:
                if logical not in present_logical:
                    continue
                current_table = logical
                src_table = adapter.tables[logical]
                sql, selected = _select_sql(adapter, logical, source_columns[src_table])
                cursor = source_conn.execute(sql)
                while True:
                    raw_rows = cursor.fetchmany(chunk_size)
                    if not raw_rows:
                        break
                    rows = [dict(zip(selected, tuple(r))) for r in raw_rows]
                    transformed = _TRANSFORMERS[logical](rows, ctx)
                    if transformed:
                        session.execute(MODEL_BY_TABLE[logical].__table__.insert(), transformed)
                        table_counts[logical] += len(transformed)
                    processed_rows += len(rows)
                    if total_expected > 0:
                        last_progress = min(99, int(processed_rows * 100 / total_expected))
                    session.execute(
                        update(ImportJob)
                        .where(ImportJob.id == job_id)
                        .values(
                            progress=last_progress,
                            stats_json={
                                "processed_rows": processed_rows,
                                "total_rows": total_expected,
                                "current_table": logical,
                                "table_counts": dict(table_counts),
                            },
                        )
                    )
                    session.commit()
                    if progress_callback is not None:
                        progress_callback(last_progress, logical)
                if logical == "meta_item_types" and ctx.item_type_parent_links:
                    session.execute(
                        update(MetaItemType),
                        [
                            {"id": child_id, "parent_sid": parent_sid}
                            for child_id, parent_sid in ctx.item_type_parent_links
                        ],
                    )
                    session.commit()
                elif logical == "libraries" and ctx.library_parent_links:
                    session.execute(
                        update(Library),
                        [
                            {"id": child_id, "parent_id": parent_id}
                            for child_id, parent_id in ctx.library_parent_links
                        ],
                    )
                    session.commit()

            if ctx.rvf_empty_plain_normalized:
                ctx.warn_once(
                    f"{ctx.rvf_empty_plain_normalized} item(s) had desc_format='rvf_binary' with an "
                    "empty desc_plain string; desc_plain was stored as NULL."
                )
            if ctx.dangling_library_refs:
                ctx.warn_once(
                    f"{ctx.dangling_library_refs} item(s) referenced a library_id not present in "
                    "snapshot.libraries; library_id was set to NULL."
                )
            if ctx.dangling_count:
                ctx.warn_once(
                    f"{ctx.dangling_count} dangling edge(s) detected during parts import "
                    f"({len(ctx.dangling_samples)} sample(s) recorded)."
                )

            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            summary: dict[str, Any] = {
                "job_id": str(job_id),
                "workspace_id": str(ws_id),
                "workspace_name": chosen_name,
                "filename": original_filename,
                "sha256": sha256,
                "source_type": "sqlite",
                "idempotent": False,
                "idempotent_hint": None,
                "table_counts": table_counts,
                "unmapped_columns": unmapped_columns,
                "unmapped_tables": unmapped_tables,
                "dangling_edge_count": ctx.dangling_count,
                "dangling_edge_samples": ctx.dangling_samples,
                "warnings": ctx.warnings,
                "duration_ms": duration_ms,
                "probe": probe,
            }
            workspace.metadata_json = {
                "import": {
                    "format": "sqlite",
                    "filename": original_filename,
                    "sha256": sha256,
                    "adapter_fingerprint": adapter_fp,
                    "adapter": adapter.to_dict(),
                    "imported_at": _utcnow().isoformat(),
                    "result": summary,
                }
            }
            job.status = ImportJobStatus.SUCCEEDED
            job.progress = 100
            job.stats_json = summary
            job.warnings_json = ctx.warnings
            job.finished_at = _utcnow()
            session.commit()
            return summary
        except Exception as exc:  # noqa: BLE001
            logger.exception("SQLite snapshot import failed for workspace %s", ws_id)
            failed_job_id: str | None = None
            try:
                session.rollback()
                session.execute(delete(Workspace).where(Workspace.id == ws_id))
                session.commit()
                failed_job = ImportJob(
                    source_type=SourceType.SQLITE,
                    filename=original_filename,
                    status=ImportJobStatus.FAILED,
                    progress=last_progress,
                    error_message=str(exc)[:2000],
                    stats_json={
                        "processed_rows": processed_rows,
                        "total_rows": total_expected,
                        "current_table": current_table,
                        "table_counts": dict(table_counts),
                    },
                    started_at=job_started_at,
                    finished_at=_utcnow(),
                )
                session.add(failed_job)
                session.commit()
                failed_job_id = str(failed_job.id)
            except Exception:  # noqa: BLE001
                logger.exception("Failed to record failed import job")
                session.rollback()
            if isinstance(exc, SnapshotImportError):
                details = dict(exc.details or {})
                if failed_job_id:
                    details["job_id"] = failed_job_id
                raise SnapshotImportError(exc.code, exc.message, exc.status_code, details) from exc
            details = {"job_id": failed_job_id} if failed_job_id else None
            raise SnapshotImportError(
                "import_failed",
                "SQLite snapshot import failed; see import job for details.",
                400,
                details,
            ) from exc
    finally:
        try:
            source_conn.close()
        except Exception:  # noqa: BLE001
            pass
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
        if engine is not None:
            try:
                engine.dispose()
            except Exception:  # noqa: BLE001
                pass
