"""ModelExchange XML 流式导入器（TASK-007）。

核心约束：
- 使用 ``lxml.etree.iterparse`` 以 ``start``/``end`` 事件流式解析 ``<ModelExchange>``，
  每处理完一个 ``<Item>`` 即清理该元素与已处理的前驱兄弟节点，避免整棵树驻留内存；
- 解析 ``<Info>``（含 ``<ExportConfig>``/``<ExportDate>``/``<ExportedItem>`` 等原始元数据）、
  ``<Meta>``（``ObjTypes``/``ItemTypes``/``PartTypes``/``AttributeTypes`` 及可选绑定/库）
  与 ``<Items>``（含 ``<Description>``/``<Attributes>``/``<Parts>``）；
- **严格区分 ``<Plain>`` 与 ``<Binary>``**：仅含 ``<Binary>`` 而无可用 ``<Plain>`` 的 Item
  一律标为 ``desc_format='rvf_binary'`` 且 ``desc_plain=NULL``（绝不用空字符串冒充已解析），
  原始 base64 负载落盘到 ``<DATA_DIR>/rvf/<workspace_id>/`` 并写入导入告警；
- 写入目标库按 ``chunk_size``（默认 1000）分批提交，每批更新 ``import_jobs.progress``；
- 同一文件 SHA-256 重复导入时不再写入数据，复用已有 workspace 并返回幂等提示；
- 解析/校验/写入失败时回滚并删除已创建的 workspace，另记一条 failed 的 import job。
"""
from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import json
import logging
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from lxml import etree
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
    SourceType,
    Workspace,
)
from app.models.enums import (
    AttributeDataType,
    BindingKind,
    DescFormat,
    VersionStatus,
)

logger = logging.getLogger(__name__)

ALLOWED_XML_EXTENSIONS = frozenset({".xml"})
CHUNK_SIZE = 1000
MAX_DANGLING_SAMPLES = 20
MAX_WARNING_XIDS = 20

# 摘要中固定输出的计数键（顺序稳定）
TABLE_COUNT_KEYS: tuple[str, ...] = (
    "workspaces",
    "meta_obj_types",
    "meta_item_types",
    "meta_part_types",
    "meta_attribute_types",
    "meta_type_attributes",
    "libraries",
    "items",
    "parts",
)

_STATUS_BY_LOWER: dict[str, VersionStatus] = {
    member.value.lower(): member for member in VersionStatus
}

_DATA_TYPE_BY_LOWER: dict[str, AttributeDataType] = {
    member.value.lower(): member for member in AttributeDataType
}

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class XmlImportError(AppError):
    """XML 导入相关错误（统一走 AppError 错误响应格式）。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Any | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _det_id(workspace_id: uuid.UUID, kind: str, key: str) -> uuid.UUID:
    return uuid.uuid5(workspace_id, f"{kind}:{key}")


def _local(tag: Any) -> str:
    """返回元素本地名（去掉 ``{namespace}`` 前缀；注释/PI 返回空串）。"""
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag


def _as_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_bool(value: Any, default: bool | None) -> bool | None:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    token = str(value).strip().lower()
    if token in {"true", "1", "yes", "y", "on"}:
        return True
    if token in {"false", "0", "no", "n", "off"}:
        return False
    return default


def _parse_int(value: Any, default: int) -> int:
    if value is None:
        return default
    text = str(value).strip()
    if not text:
        return default
    try:
        return int(text)
    except ValueError:
        try:
            return int(float(text))
        except ValueError:
            return default


def _safe_filename_component(value: str, max_length: int = 80) -> str:
    stripped = value.strip("._")
    cleaned = _SAFE_NAME_RE.sub("_", value).strip("._") or "item"
    # 仅当原始值未被替换且未超长时直接使用清理结果；
    # 发生字符替换（如 a/b 与 a_b 都会变成 a_b）时也追加原值短哈希，避免落盘撞名
    if cleaned == stripped and len(cleaned) <= max_length:
        return cleaned
    suffix = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"{cleaned[: max_length - 13]}_{suffix}"


def _element_text(elem: etree._Element) -> str:
    return "".join(elem.itertext())


def _find_child(elem: etree._Element, local_name: str) -> etree._Element | None:
    for child in elem:
        if _local(child.tag) == local_name:
            return child
    return None


def _find_children(elem: etree._Element, local_name: str) -> list[etree._Element]:
    return [child for child in elem if _local(child.tag) == local_name]


def _clear_element(elem: etree._Element) -> None:
    """清理已处理元素并删除其前驱兄弟，控制流式解析的内存峰值。"""
    parent = elem.getparent()
    elem.clear()
    while elem.getprevious() is not None and parent is not None:
        del parent[0]


class _CountingReader:
    """包装二进制文件对象，记录解析器已读取字节数用于进度估算。"""

    def __init__(self, path: Path) -> None:
        self._fh = path.open("rb")
        self.size = path.stat().st_size
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        data = self._fh.read(size)
        if data:
            self.bytes_read += len(data)
        return data

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# 解析状态
# ---------------------------------------------------------------------------
@dataclass
class _XmlImportState:
    workspace_id: uuid.UUID
    session: Session
    job_id: uuid.UUID
    chunk_size: int
    rvf_store_dir: Path | None
    progress_callback: Callable[[int, str], None] | None
    reader: _CountingReader

    started_at: float = 0.0
    root_seen: bool = False
    root_version: str | None = None
    root_generator: str | None = None
    root_attributes: dict[str, str] = field(default_factory=dict)

    info_raw: dict[str, Any] = field(default_factory=dict)
    info_name: str | None = None
    export_date: str | None = None
    export_config: dict[str, Any] = field(default_factory=dict)

    saw_meta: bool = False
    saw_items: bool = False
    meta_loaded: bool = False
    meta_inserted: bool = False

    # 元模型原始收集
    obj_types_raw: list[dict[str, Any]] = field(default_factory=list)
    item_types_raw: list[dict[str, Any]] = field(default_factory=list)
    part_types_raw: list[dict[str, Any]] = field(default_factory=list)
    attribute_types_raw: list[dict[str, Any]] = field(default_factory=list)
    type_attributes_raw: list[dict[str, Any]] = field(default_factory=list)
    libraries_raw: list[dict[str, Any]] = field(default_factory=list)

    # 元模型查找表
    obj_type_sids: set[str] = field(default_factory=set)
    item_type_sids: set[str] = field(default_factory=set)
    part_type_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    attribute_type_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    item_type_by_xid: dict[str, str] = field(default_factory=dict)

    # 库（libraries）：key → 行数据；新行与父子关系延迟插入/回填
    libraries: dict[str, dict[str, Any]] = field(default_factory=dict)
    new_library_rows: list[dict[str, Any]] = field(default_factory=list)
    library_parent_links: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)
    libraries_auto_created: int = 0

    # 实例缓冲
    item_rows: list[dict[str, Any]] = field(default_factory=list)
    part_rows: list[dict[str, Any]] = field(default_factory=list)
    xids: dict[str, uuid.UUID] = field(default_factory=dict)
    part_xids: set[str] = field(default_factory=set)
    pending_by_target: dict[str, list[tuple[uuid.UUID, str | None, str | None]]] = field(
        default_factory=dict
    )

    table_counts: dict[str, int] = field(
        default_factory=lambda: {key: 0 for key in TABLE_COUNT_KEYS}
    )

    # RVF 与告警统计
    rvf_binary_items: list[dict[str, Any]] = field(default_factory=list)
    rvf_files_written: list[Path] = field(default_factory=list)
    invalid_base64_xids: list[str] = field(default_factory=list)
    empty_plain_count: int = 0
    mixed_description_count: int = 0
    unknown_status_count: int = 0
    unknown_attribute_count: int = 0
    attribute_conversion_errors: int = 0
    invalid_sort_order_count: int = 0
    part_owner_type_mismatch: int = 0
    invalid_part_type_refs: list[str] = field(default_factory=list)

    dangling_count: int = 0
    dangling_samples: list[dict[str, Any]] = field(default_factory=list)

    processed_items: int = 0
    processed_parts: int = 0
    last_progress: int = 0
    warnings: list[str] = field(default_factory=list)

    def warn_once(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def add_dangling(
        self,
        *,
        reason: str,
        part_external_xid: str | None,
        owner_external_xid: str | None,
        def_external_xid: str | None,
    ) -> None:
        self.dangling_count += 1
        if len(self.dangling_samples) < MAX_DANGLING_SAMPLES:
            self.dangling_samples.append(
                {
                    "part_external_xid": part_external_xid,
                    "owner_external_xid": owner_external_xid,
                    "def_external_xid": def_external_xid,
                    "reason": reason,
                }
            )


# ---------------------------------------------------------------------------
# Info / Meta 解析
# ---------------------------------------------------------------------------
def _element_to_value(elem: etree._Element) -> Any:
    children = [child for child in elem if _local(child.tag)]
    if not children:
        return _element_text(elem).strip() if elem.text is not None else ""
    result: dict[str, Any] = {}
    for child in children:
        result[_local(child.tag)] = _element_to_value(child)
    return result


def _handle_info(state: _XmlImportState, elem: etree._Element) -> None:
    raw: dict[str, Any] = {}
    for child in elem:
        name = _local(child.tag)
        if not name:
            continue
        raw[name] = _element_to_value(child)
    state.info_raw = raw
    state.info_name = _as_str(raw.get("Name"))
    state.export_date = _as_str(raw.get("ExportDate"))

    config_raw = raw.get("ExportConfig")
    if isinstance(config_raw, dict):
        lowered = {str(k).lower(): v for k, v in config_raw.items()}

        def pick(*keys: str) -> Any:
            for key in keys:
                if key in lowered:
                    return lowered[key]
            return None

        state.export_config = {
            "include_plain_descriptions": _parse_bool(
                pick("includeplaindescriptionsvalue", "includeplaindescriptions"), None
            ),
            "include_binary_descriptions": _parse_bool(
                pick("includebinarydescriptionsvalue", "includebinarydescriptions"), None
            ),
            "include_parts": _parse_bool(pick("includepartsvalue", "includeparts"), None),
            "include_meta_model": _parse_bool(
                pick("includemetamodelvalue", "includemetamodel"), None
            ),
            "raw": {str(k): str(v) for k, v in config_raw.items()},
        }
    else:
        state.export_config = {
            "include_plain_descriptions": None,
            "include_binary_descriptions": None,
            "include_parts": None,
            "include_meta_model": None,
            "raw": {},
        }


def _ensure_library(state: _XmlImportState, key: str) -> uuid.UUID:
    """按库 key 取或自动创建库行（XML 导出可能不含库定义，仅在 Item 上引用 key）。"""
    existing = state.libraries.get(key)
    if existing is not None:
        return existing["id"]
    library_id = _det_id(state.workspace_id, "libraries", key)
    row = {
        "id": library_id,
        "workspace_id": state.workspace_id,
        "parent_id": None,
        "name": key[:200],
        "inherit_acl": True,
        "description": None,
    }
    state.libraries[key] = {"id": library_id, "row": row, "explicit": False, "inserted": False}
    state.new_library_rows.append(row)
    state.libraries_auto_created += 1
    return library_id


def _register_explicit_libraries(state: _XmlImportState) -> None:
    for raw in state.libraries_raw:
        key = _as_str(raw.get("key")) or _as_str(raw.get("id"))
        if key is None:
            state.warn_once("A <Library> element without id/key was ignored.")
            continue
        name = _as_str(raw.get("name")) or key
        description = _as_str(raw.get("description"))
        existing = state.libraries.get(key)
        if existing is not None and existing["explicit"]:
            state.warn_once(f"Duplicate <Library> definition for '{key}'; first definition kept.")
            continue
        if existing is not None and not existing["explicit"]:
            # 之前已被占位创建，回填显式名称/描述
            existing["explicit"] = True
            existing["row"]["name"] = name[:200]
            existing["row"]["description"] = description
            if state.libraries_auto_created > 0:
                state.libraries_auto_created -= 1
        else:
            library_id = _det_id(state.workspace_id, "libraries", key)
            row = {
                "id": library_id,
                "workspace_id": state.workspace_id,
                "parent_id": None,
                "name": name[:200],
                "inherit_acl": True,
                "description": description,
            }
            state.libraries[key] = {
                "id": library_id,
                "row": row,
                "explicit": True,
                "inserted": False,
            }
            state.new_library_rows.append(row)
        parent_key = _as_str(raw.get("parent_key"))
        if parent_key:
            if parent_key == key:
                state.warn_once(f"Library '{key}' references itself as parent; ignored.")
            else:
                parent_id = _ensure_library(state, parent_key)
                state.library_parent_links.append((state.libraries[key]["id"], parent_id))


def _handle_meta_end(state: _XmlImportState) -> None:
    """校验并写入元模型（此时尚未解析任何 Item）。"""
    if state.meta_loaded:
        state.warn_once("Multiple <Meta> sections encountered; subsequent sections were ignored.")
        return
    state.meta_loaded = True

    # --- ObjTypes ---
    seen_sids: set[str] = set()
    obj_rows: list[dict[str, Any]] = []
    for raw in state.obj_types_raw:
        sid = _as_str(raw.get("sid"))
        if sid is None:
            raise XmlImportError("invalid_meta", "An <ObjType> element is missing the sid attribute.", 400)
        if sid in seen_sids:
            raise XmlImportError(
                "duplicate_meta_sid",
                f"Duplicate ObjType sid '{sid}'.",
                400,
                details={"table": "meta_obj_types", "sid": sid},
            )
        seen_sids.add(sid)
        state.obj_type_sids.add(sid)
        obj_rows.append(
            {
                "id": _det_id(state.workspace_id, "meta_obj_types", sid),
                "workspace_id": state.workspace_id,
                "sid": sid[:128],
                "name": (_as_str(raw.get("name")) or sid)[:200],
                "description": _as_str(raw.get("description")),
            }
        )
    state.table_counts["meta_obj_types"] = len(obj_rows)

    # --- ItemTypes ---
    seen_sids = set()
    raw_item_types: list[tuple[str, str, str | None, str | None, bool]] = []
    for raw in state.item_types_raw:
        sid = _as_str(raw.get("sid"))
        if sid is None:
            raise XmlImportError("invalid_meta", "An <ItemType> element is missing the sid attribute.", 400)
        if sid in seen_sids:
            raise XmlImportError(
                "duplicate_meta_sid",
                f"Duplicate ItemType sid '{sid}'.",
                400,
                details={"table": "meta_item_types", "sid": sid},
            )
        seen_sids.add(sid)
        state.item_type_sids.add(sid)
        raw_item_types.append(
            (
                sid,
                (_as_str(raw.get("name")) or sid)[:200],
                _as_str(raw.get("parent_sid")),
                _as_str(raw.get("description")),
                bool(raw.get("abstract")),
            )
        )
    item_rows: list[dict[str, Any]] = []
    for sid, name, parent_sid, description, abstract in raw_item_types:
        if parent_sid is not None and parent_sid not in state.item_type_sids:
            state.warn_once(
                f"ItemType '{sid}' references unknown parentSid '{parent_sid}'; parent_sid was set to NULL."
            )
            parent_sid = None
        item_rows.append(
            {
                "id": _det_id(state.workspace_id, "meta_item_types", sid),
                "workspace_id": state.workspace_id,
                "sid": sid[:128],
                "name": name,
                "parent_sid": parent_sid[:128] if parent_sid else None,
                "abstract": abstract,
                "default_view_id": None,
                "icon": None,
                "description_plain": description,
            }
        )
    state.table_counts["meta_item_types"] = len(item_rows)

    # --- PartTypes ---
    seen_sids = set()
    part_rows: list[dict[str, Any]] = []
    for raw in state.part_types_raw:
        sid = _as_str(raw.get("sid"))
        if sid is None:
            raise XmlImportError("invalid_meta", "A <PartType> element is missing the sid attribute.", 400)
        if sid in seen_sids:
            raise XmlImportError(
                "duplicate_meta_sid",
                f"Duplicate PartType sid '{sid}'.",
                400,
                details={"table": "meta_part_types", "sid": sid},
            )
        seen_sids.add(sid)
        owner_sid = _as_str(raw.get("owner_type_sid"))
        def_sid = _as_str(raw.get("def_obj_type_sid"))
        if owner_sid is None or owner_sid not in state.item_type_sids:
            raise XmlImportError(
                "unknown_part_type_reference",
                f"PartType '{sid}' references unknown ownerTypeSid '{owner_sid}'.",
                400,
                details={"part_type_sid": sid, "owner_type_sid": owner_sid},
            )
        if def_sid is None or def_sid not in state.obj_type_sids:
            raise XmlImportError(
                "unknown_part_type_reference",
                f"PartType '{sid}' references unknown defObjTypeSid '{def_sid}'.",
                400,
                details={"part_type_sid": sid, "def_obj_type_sid": def_sid},
            )
        multiplicity = (_as_str(raw.get("multiplicity")) or "0..*")[:32]
        is_reference = bool(raw.get("is_reference"))
        part_type = {
            "sid": sid,
            "name": (_as_str(raw.get("name")) or sid)[:200],
            "owner_item_type_sid": owner_sid,
            "def_obj_type_sid": def_sid,
            "multiplicity": multiplicity,
            "is_reference": is_reference,
            "description_plain": _as_str(raw.get("description")),
        }
        state.part_type_map[sid] = part_type
        part_rows.append(
            {
                "id": _det_id(state.workspace_id, "meta_part_types", sid),
                "workspace_id": state.workspace_id,
                **part_type,
            }
        )
    state.table_counts["meta_part_types"] = len(part_rows)

    # --- AttributeTypes ---
    seen_sids = set()
    attr_rows: list[dict[str, Any]] = []
    for raw in state.attribute_types_raw:
        sid = _as_str(raw.get("sid"))
        if sid is None:
            raise XmlImportError(
                "invalid_meta", "An <AttributeType> element is missing the sid attribute.", 400
            )
        if sid in seen_sids:
            raise XmlImportError(
                "duplicate_meta_sid",
                f"Duplicate AttributeType sid '{sid}'.",
                400,
                details={"table": "meta_attribute_types", "sid": sid},
            )
        seen_sids.add(sid)
        data_type_token = (_as_str(raw.get("data_type")) or "string").lower()
        data_type = _DATA_TYPE_BY_LOWER.get(data_type_token)
        if data_type is None:
            state.warn_once(
                f"AttributeType '{sid}' has unsupported dataType '{raw.get('data_type')}'; "
                "defaulted to 'string'."
            )
            data_type = AttributeDataType.STRING
        enum_values = raw.get("enum_values") or None
        default_value = raw.get("default_value")
        attr_type = {
            "sid": sid,
            "data_type": data_type,
            "is_multivalue": bool(raw.get("is_multivalue")),
            "enum_values": enum_values,
        }
        state.attribute_type_map[sid] = attr_type
        attr_rows.append(
            {
                "id": _det_id(state.workspace_id, "meta_attribute_types", sid),
                "workspace_id": state.workspace_id,
                "sid": sid[:128],
                "name": (_as_str(raw.get("name")) or sid)[:200],
                "data_type": data_type,
                "enum_values": enum_values,
                "default_value": default_value,
                "is_multivalue": bool(raw.get("is_multivalue")),
                "unit": (_as_str(raw.get("unit")) or None),
                "description_plain": _as_str(raw.get("description")),
            }
        )
    state.table_counts["meta_attribute_types"] = len(attr_rows)

    # --- TypeAttributes（可选绑定） ---
    binding_rows: list[dict[str, Any]] = []
    seen_bindings: set[tuple[str, str, str]] = set()
    for raw in state.type_attributes_raw:
        attr_sid = _as_str(raw.get("attribute_type_sid"))
        owner_sid = _as_str(raw.get("owner_type_sid"))
        bind_token = (_as_str(raw.get("bind_type")) or "item").lower()
        if attr_sid is None or owner_sid is None:
            state.warn_once("A <TypeAttribute> without ownerTypeSid/attributeTypeSid was ignored.")
            continue
        if attr_sid not in state.attribute_type_map:
            state.warn_once(
                f"TypeAttribute for owner '{owner_sid}' references unknown AttributeType "
                f"'{attr_sid}'; binding ignored."
            )
            continue
        if bind_token not in {"item", "part"}:
            state.warn_once(
                f"TypeAttribute for owner '{owner_sid}' has unsupported bindType '{bind_token}'; ignored."
            )
            continue
        known_owner = (
            owner_sid in state.item_type_sids
            if bind_token == "item"
            else owner_sid in state.part_type_map
        )
        if not known_owner:
            state.warn_once(
                f"TypeAttribute references unknown {bind_token} type '{owner_sid}'; binding ignored."
            )
            continue
        key = (bind_token, owner_sid, attr_sid)
        if key in seen_bindings:
            continue
        seen_bindings.add(key)
        binding_rows.append(
            {
                "id": _det_id(
                    state.workspace_id,
                    "meta_type_attributes",
                    f"{bind_token}:{owner_sid}:{attr_sid}",
                ),
                "workspace_id": state.workspace_id,
                "bind_type": BindingKind(bind_token),
                "owner_type_sid": owner_sid[:128],
                "attribute_type_sid": attr_sid[:128],
                "is_required": bool(raw.get("is_required")),
                "is_primary": bool(raw.get("is_primary")),
                "sort_order": int(raw.get("sort_order") or 0),
            }
        )
    state.table_counts["meta_type_attributes"] = len(binding_rows)

    # --- Libraries（可选，可先于/缺省于 Items 引用） ---
    _register_explicit_libraries(state)

    session = state.session
    if obj_rows:
        session.execute(MetaObjType.__table__.insert(), obj_rows)
    if item_rows:
        session.execute(MetaItemType.__table__.insert(), item_rows)
    if part_rows:
        session.execute(MetaPartType.__table__.insert(), part_rows)
    if attr_rows:
        session.execute(MetaAttributeType.__table__.insert(), attr_rows)
    if binding_rows:
        session.execute(MetaTypeAttribute.__table__.insert(), binding_rows)
    session.execute(
        update(ImportJob)
        .where(ImportJob.id == state.job_id)
        .values(
            progress=5,
            stats_json={
                "phase": "meta",
                "table_counts": dict(state.table_counts),
                "processed_items": 0,
                "processed_parts": 0,
            },
        )
    )
    session.commit()
    state.meta_inserted = True
    state.last_progress = 5


def _handle_meta_raw(
    state: _XmlImportState,
    *,
    kind: str,
    elem: etree._Element,
) -> None:
    attrib = elem.attrib
    if kind == "ObjType":
        state.obj_types_raw.append(
            {
                "sid": _as_str(attrib.get("sid")),
                "name": _as_str(attrib.get("name")),
                "description": _as_str(attrib.get("description")) or _as_str(attrib.get("descriptionPlain")),
            }
        )
    elif kind == "ItemType":
        state.item_types_raw.append(
            {
                "sid": _as_str(attrib.get("sid")),
                "name": _as_str(attrib.get("name")),
                "parent_sid": _as_str(attrib.get("parentSid")) or _as_str(attrib.get("parent")),
                "abstract": _parse_bool(attrib.get("abstract"), False),
                "description": _as_str(attrib.get("description")) or _as_str(attrib.get("descriptionPlain")),
            }
        )
    elif kind == "PartType":
        state.part_types_raw.append(
            {
                "sid": _as_str(attrib.get("sid")),
                "name": _as_str(attrib.get("name")),
                "owner_type_sid": _as_str(attrib.get("ownerTypeSid"))
                or _as_str(attrib.get("ownerItemTypeSid")),
                "def_obj_type_sid": _as_str(attrib.get("defObjTypeSid"))
                or _as_str(attrib.get("defObjType")),
                "multiplicity": _as_str(attrib.get("multiplicity")),
                "is_reference": _parse_bool(attrib.get("isReference"), False),
                "description": _as_str(attrib.get("description")) or _as_str(attrib.get("descriptionPlain")),
            }
        )
    elif kind == "AttributeType":
        enum_values: list[str] = []
        enum_wrapper = _find_child(elem, "EnumValues")
        if enum_wrapper is not None:
            for enum_el in _find_children(enum_wrapper, "EnumValue"):
                text = _as_str(_element_text(enum_el))
                if text is not None:
                    enum_values.append(text)
        default_raw = _as_str(attrib.get("defaultValue"))
        data_type_token = (_as_str(attrib.get("dataType")) or _as_str(attrib.get("data_type")) or "string").lower()
        default_value = None
        if default_raw is not None:
            inferred = _DATA_TYPE_BY_LOWER.get(data_type_token)
            default_value = (
                _convert_attr_scalar(state, {"data_type": inferred}, default_raw, strict=False)
                if inferred is not None
                else default_raw
            )
        state.attribute_types_raw.append(
            {
                "sid": _as_str(attrib.get("sid")),
                "name": _as_str(attrib.get("name")),
                "data_type": _as_str(attrib.get("dataType"))
                or _as_str(attrib.get("data_type")),
                "is_multivalue": _parse_bool(
                    attrib.get("isMultivalue") or attrib.get("is_multivalue"), False
                ),
                "unit": _as_str(attrib.get("unit")),
                "default_value": default_value,
                "enum_values": enum_values or None,
                "description": _as_str(attrib.get("description")) or _as_str(attrib.get("descriptionPlain")),
            }
        )
    elif kind == "TypeAttribute":
        state.type_attributes_raw.append(
            {
                "bind_type": _as_str(attrib.get("bindType")) or _as_str(attrib.get("bind_type")),
                "owner_type_sid": _as_str(attrib.get("ownerTypeSid"))
                or _as_str(attrib.get("owner_type_sid")),
                "attribute_type_sid": _as_str(attrib.get("attributeTypeSid"))
                or _as_str(attrib.get("attribute_type_sid")),
                "is_required": _parse_bool(
                    attrib.get("isRequired") or attrib.get("is_required"), False
                ),
                "is_primary": _parse_bool(
                    attrib.get("isPrimary") or attrib.get("is_primary"), False
                ),
                "sort_order": _parse_int(
                    attrib.get("sortOrder") or attrib.get("sort_order"), 0
                ),
            }
        )
    elif kind == "Library":
        state.libraries_raw.append(
            {
                "key": _as_str(attrib.get("key")) or _as_str(attrib.get("id")),
                "name": _as_str(attrib.get("name")),
                "description": _as_str(attrib.get("description")),
                "parent_key": _as_str(attrib.get("parentId"))
                or _as_str(attrib.get("parent")),
            }
        )


# ---------------------------------------------------------------------------
# 属性值转换
# ---------------------------------------------------------------------------
def _convert_attr_scalar(
    state: _XmlImportState,
    attr_type: dict[str, Any] | None,
    raw: str | None,
    *,
    strict: bool = True,
) -> Any:
    if raw is None:
        return None
    if attr_type is None:
        if strict:
            state.unknown_attribute_count += 1
        return raw
    data_type: AttributeDataType = attr_type["data_type"]
    if data_type in {
        AttributeDataType.STRING,
        AttributeDataType.TEXT,
        AttributeDataType.XML,
        AttributeDataType.DATE,
        AttributeDataType.ENUM,
    }:
        return raw
    if data_type is AttributeDataType.INT:
        try:
            return int(raw.strip())
        except ValueError:
            if strict:
                state.attribute_conversion_errors += 1
            return raw
    if data_type is AttributeDataType.FLOAT:
        try:
            return float(raw.strip())
        except ValueError:
            if strict:
                state.attribute_conversion_errors += 1
            return raw
    if data_type is AttributeDataType.BOOL:
        parsed = _parse_bool(raw, None)
        if parsed is None:
            if strict:
                state.attribute_conversion_errors += 1
            return raw
        return parsed
    return raw


def _parse_attributes(state: _XmlImportState, elem: etree._Element, context: str) -> dict[str, Any]:
    attrs_el = _find_child(elem, "Attributes")
    if attrs_el is None:
        return {}
    result: dict[str, Any] = {}
    for attr_el in _find_children(attrs_el, "Attribute"):
        sid = _as_str(attr_el.get("sid")) or _as_str(attr_el.get("name"))
        if sid is None:
            state.unknown_attribute_count += 1
            continue
        raw_value = attr_el.get("value")
        if raw_value is None:
            raw_value = _element_text(attr_el).strip()
        attr_type = state.attribute_type_map.get(sid)
        if attr_type is None:
            state.unknown_attribute_count += 1
            result[sid] = raw_value
            continue
        if attr_type["is_multivalue"]:
            parsed_values: list[Any] = []
            text = raw_value.strip()
            if text.startswith("["):
                try:
                    candidate = json.loads(text)
                except ValueError:
                    candidate = None
                if isinstance(candidate, list):
                    parsed_values = [
                        _convert_attr_scalar(state, attr_type, str(v)) for v in candidate
                    ]
                else:
                    parsed_values = [_convert_attr_scalar(state, attr_type, raw_value)]
            else:
                parsed_values = [_convert_attr_scalar(state, attr_type, raw_value)]
            existing = result.get(sid)
            if isinstance(existing, list):
                existing.extend(parsed_values)
            else:
                result[sid] = parsed_values
        else:
            result[sid] = _convert_attr_scalar(state, attr_type, raw_value)
    return result


# ---------------------------------------------------------------------------
# Description / RVF 解析
# ---------------------------------------------------------------------------
def _store_binary_payload(
    state: _XmlImportState, external_xid: str, binary_els: list[etree._Element]
) -> dict[str, Any]:
    """将 <Binary> 负载（base64 文本）落盘并返回引用与校验信息。"""
    chunks = [(_element_text(el) or "").strip() for el in binary_els]
    payload_text = "".join(chunk for chunk in chunks if chunk)
    payload_bytes = payload_text.encode("utf-8")
    payload_sha256 = hashlib.sha256(payload_bytes).hexdigest()
    compact = re.sub(r"\s+", "", payload_text)
    base64_valid = True
    if not compact:
        base64_valid = False
    else:
        try:
            base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError):
            base64_valid = False

    desc_raw_ref: str | None = None
    if state.rvf_store_dir is not None:
        directory = state.rvf_store_dir / str(state.workspace_id)
        directory.mkdir(parents=True, exist_ok=True)
        filename = f"{_safe_filename_component(external_xid)}.rvf.b64"
        base_dir = directory.resolve()
        target = (base_dir / filename).resolve()
        # 纵深防御：落盘路径必须仍位于 RVF 目录直属子文件中，拒绝任何路径穿越
        if target.parent != base_dir or target.name != filename:
            raise XmlImportError(
                "invalid_rvf_path",
                f"Refusing to write RVF payload outside the RVF store directory: {filename!r}",
                400,
                details={"external_xid": external_xid},
            )
        target.write_bytes(payload_bytes)
        state.rvf_files_written.append(target)
        desc_raw_ref = f"rvf/{state.workspace_id}/{filename}"

    return {
        "desc_raw_ref": desc_raw_ref,
        "payload_bytes": len(payload_bytes),
        "payload_sha256": payload_sha256,
        "base64_valid": base64_valid,
    }


def _parse_description(
    state: _XmlImportState, item_el: etree._Element, external_xid: str
) -> tuple[DescFormat, str | None, str | None]:
    """解析 <Description>，严格区分 <Plain> 与 <Binary>。

    返回 ``(desc_format, desc_plain, desc_raw_ref)``。任何情况下：
    ``desc_format == RVF_BINARY`` 时 ``desc_plain`` 必为 ``None``。
    """
    desc_el = _find_child(item_el, "Description")
    if desc_el is None:
        return DescFormat.NONE, None, None

    plain_el = _find_child(desc_el, "Plain")
    html_el = _find_child(desc_el, "Html") or _find_child(desc_el, "RichText")
    binary_els = _find_children(desc_el, "Binary")

    plain_text = _element_text(plain_el) if plain_el is not None else None
    html_text = _element_text(html_el) if html_el is not None else None

    if plain_text is not None and plain_text.strip():
        desc_raw_ref = None
        if binary_els:
            # 纯文本与二进制同时存在：以纯文本为准，同时保留原始二进制引用
            stored = _store_binary_payload(state, external_xid, binary_els)
            desc_raw_ref = stored["desc_raw_ref"]
            state.mixed_description_count += 1
        return DescFormat.PLAIN, plain_text, desc_raw_ref

    if html_text is not None and html_text.strip():
        desc_raw_ref = None
        if binary_els:
            stored = _store_binary_payload(state, external_xid, binary_els)
            desc_raw_ref = stored["desc_raw_ref"]
            state.mixed_description_count += 1
        return DescFormat.HTML, html_text, desc_raw_ref

    if binary_els:
        # 仅有 <Binary>（或 <Plain> 为空/空白且存在 <Binary>）：绝不留空串冒充已解析
        stored = _store_binary_payload(state, external_xid, binary_els)
        state.rvf_binary_items.append(
            {
                "external_xid": external_xid,
                "desc_raw_ref": stored["desc_raw_ref"],
                "payload_bytes": stored["payload_bytes"],
                "payload_sha256": stored["payload_sha256"],
                "base64_valid": stored["base64_valid"],
            }
        )
        if not stored["base64_valid"]:
            state.invalid_base64_xids.append(external_xid)
        return DescFormat.RVF_BINARY, None, stored["desc_raw_ref"]

    if plain_text is not None:
        # <Plain> 存在但为空且无 <Binary>：视为无描述，不写入空字符串
        state.empty_plain_count += 1
        return DescFormat.NONE, None, None

    return DescFormat.NONE, None, None


# ---------------------------------------------------------------------------
# Item / Part 解析
# ---------------------------------------------------------------------------
def _parse_status(state: _XmlImportState, raw: str | None, xid: str) -> VersionStatus:
    if raw is None:
        return VersionStatus.IN_WORK
    status = _STATUS_BY_LOWER.get(raw.strip().lower())
    if status is None:
        state.unknown_status_count += 1
        return VersionStatus.IN_WORK
    return status


def _handle_item(state: _XmlImportState, elem: etree._Element) -> None:
    if not state.meta_inserted:
        if not state.saw_meta:
            raise XmlImportError(
                "missing_meta_section",
                "An <Item> was encountered before any <Meta> section; <Meta> must precede <Items>.",
                400,
            )
        raise XmlImportError(
            "missing_meta_section",
            "<Meta> was present but could not be loaded before <Items>.",
            400,
        )

    attrib = elem.attrib
    xid = (
        _as_str(attrib.get("xid"))
        or _as_str(attrib.get("externalXid"))
        or _as_str(attrib.get("id"))
    )
    if xid is None:
        raise XmlImportError("invalid_item", "An <Item> element is missing the xid attribute.", 400)
    if len(xid) > 128:
        raise XmlImportError(
            "invalid_item",
            f"Item xid exceeds 128 characters: '{xid[:40]}...'.",
            400,
            details={"xid": xid[:128], "length": len(xid)},
        )
    if xid in state.xids:
        raise XmlImportError(
            "duplicate_item_xid",
            f"Duplicate <Item> xid '{xid}'.",
            400,
            details={"xid": xid},
        )

    type_sid = _as_str(attrib.get("typeSid")) or _as_str(attrib.get("itemTypeSid"))
    if type_sid is None:
        raise XmlImportError(
            "invalid_item",
            f"Item '{xid}' is missing the typeSid attribute.",
            400,
            details={"xid": xid},
        )
    if type_sid not in state.item_type_sids:
        raise XmlImportError(
            "unknown_item_type",
            f"Item '{xid}' references unknown ItemType '{type_sid}' (not defined in <Meta>/<ItemTypes>).",
            400,
            details={"xid": xid, "type_sid": type_sid},
        )

    item_id = _det_id(state.workspace_id, "items", xid)
    state.xids[xid] = item_id
    state.item_type_by_xid[xid] = type_sid

    version_label = (_as_str(attrib.get("version")) or "1")[:64]
    version_num = _parse_int(attrib.get("versionNum"), 1)
    if version_num < 1:
        version_num = 1
    status_raw = _as_str(attrib.get("status"))
    status = _parse_status(state, status_raw, xid)
    is_latest = bool(_parse_bool(attrib.get("isLatest"), True))
    is_frozen = status is VersionStatus.RELEASED

    library_key = _as_str(attrib.get("library")) or _as_str(attrib.get("libraryId"))
    library_id = _ensure_library(state, library_key) if library_key else None

    attributes = _parse_attributes(state, elem, f"Item {xid}")
    desc_format, desc_plain, desc_raw_ref = _parse_description(state, elem, xid)

    # 防御性断言：rvf_binary 的 desc_plain 永远不得是空串
    if desc_format is DescFormat.RVF_BINARY and desc_plain is not None:
        raise XmlImportError(
            "rvf_plain_invariant",
            f"Item '{xid}' has desc_format='rvf_binary' but a non-null desc_plain.",
            500,
        )

    state.item_rows.append(
        {
            "id": item_id,
            "workspace_id": state.workspace_id,
            "external_xid": xid,
            "lineage_id": _det_id(state.workspace_id, "lineage", xid),
            "item_type_sid": type_sid,
            "library_id": library_id,
            "name": (_as_str(attrib.get("name")) or xid)[:300],
            "version_label": version_label,
            "version_num": version_num,
            "is_latest": is_latest,
            "status": status,
            "is_frozen": is_frozen,
            "attributes": attributes,
            "desc_format": desc_format,
            "desc_plain": desc_plain,
            "desc_raw_ref": desc_raw_ref,
            "owner_user_id": None,
            "created_by": None,
        }
    )
    state.processed_items += 1

    parts_el = _find_child(elem, "Parts")
    if parts_el is not None:
        for index, part_el in enumerate(_find_children(parts_el, "Part")):
            _handle_part(
                state,
                part_el,
                owner_xid=xid,
                owner_id=item_id,
                owner_type=type_sid,
                index=index,
            )

    if len(state.item_rows) >= state.chunk_size:
        _flush(state)


def _handle_part(
    state: _XmlImportState,
    part_el: etree._Element,
    *,
    owner_xid: str,
    owner_id: uuid.UUID,
    owner_type: str,
    index: int,
) -> None:
    attrib = part_el.attrib
    part_type_sid = _as_str(attrib.get("partTypeSid")) or _as_str(attrib.get("typeSid"))
    if part_type_sid is None:
        raise XmlImportError(
            "invalid_part",
            f"A <Part> of item '{owner_xid}' is missing the partTypeSid attribute.",
            400,
            details={"owner_xid": owner_xid},
        )
    part_type = state.part_type_map.get(part_type_sid)
    if part_type is None:
        raise XmlImportError(
            "unknown_part_type",
            f"Part of item '{owner_xid}' references unknown PartType '{part_type_sid}' "
            "(not defined in <Meta>/<PartTypes>).",
            400,
            details={"owner_xid": owner_xid, "part_type_sid": part_type_sid},
        )
    if part_type["owner_item_type_sid"] != owner_type:
        state.part_owner_type_mismatch += 1

    part_xid = _as_str(attrib.get("xid")) or _as_str(attrib.get("externalXid"))
    if part_xid is None:
        part_xid = f"{owner_xid}~part~{index}"
    if len(part_xid) > 128:
        raise XmlImportError(
            "invalid_part",
            f"Part xid exceeds 128 characters: '{part_xid[:40]}...'.",
            400,
            details={"owner_xid": owner_xid, "length": len(part_xid)},
        )
    if part_xid in state.part_xids:
        raise XmlImportError(
            "duplicate_part_xid",
            f"Duplicate <Part> xid '{part_xid}'.",
            400,
            details={"part_xid": part_xid},
        )
    state.part_xids.add(part_xid)

    part_id = _det_id(state.workspace_id, "parts", part_xid)
    def_xid = (
        _as_str(attrib.get("defXid"))
        or _as_str(attrib.get("defExternalXid"))
        or _as_str(attrib.get("defItemXid"))
    )
    def_item_id: uuid.UUID | None = None
    if def_xid is not None:
        def_item_id = state.xids.get(def_xid)
        if def_item_id is None:
            # 目标 Item 尚未出现（前向引用），先插 NULL，待目标解析后回填
            state.pending_by_target.setdefault(def_xid, []).append(
                (part_id, part_xid, owner_xid)
            )
    else:
        state.add_dangling(
            reason="null_target",
            part_external_xid=part_xid,
            owner_external_xid=owner_xid,
            def_external_xid=None,
        )

    sort_raw = attrib.get("sortOrder")
    sort_order = _parse_int(sort_raw, 0)
    if sort_raw is not None and str(sort_raw).strip() and not str(sort_raw).strip().lstrip("-").isdigit():
        state.invalid_sort_order_count += 1

    state.part_rows.append(
        {
            "id": part_id,
            "workspace_id": state.workspace_id,
            "external_xid": part_xid,
            "part_type_sid": part_type_sid,
            "owner_item_id": owner_id,
            "def_item_id": def_item_id,
            "part_name": _as_str(attrib.get("name")),
            "sort_order": sort_order,
            "attributes": _parse_attributes(state, part_el, f"Part {part_xid}"),
        }
    )
    state.processed_parts += 1


# ---------------------------------------------------------------------------
# 分批写入与进度
# ---------------------------------------------------------------------------
def _flush(state: _XmlImportState) -> None:
    """批量写入缓冲的 items/parts 并回填前向引用的 def_item_id。"""
    session = state.session
    wrote_anything = False

    if state.new_library_rows:
        session.execute(Library.__table__.insert(), state.new_library_rows)
        state.table_counts["libraries"] += len(state.new_library_rows)
        state.new_library_rows.clear()
        wrote_anything = True
    if state.library_parent_links:
        session.execute(
            update(Library),
            [
                {"id": child_id, "parent_id": parent_id}
                for child_id, parent_id in state.library_parent_links
            ],
        )
        state.library_parent_links.clear()
        wrote_anything = True

    if state.item_rows:
        session.execute(Item.__table__.insert(), state.item_rows)
        state.table_counts["items"] += len(state.item_rows)
        state.item_rows.clear()
        wrote_anything = True

    if state.part_rows:
        session.execute(Part.__table__.insert(), state.part_rows)
        state.table_counts["parts"] += len(state.part_rows)
        state.part_rows.clear()
        wrote_anything = True

    resolved_keys = [key for key in state.pending_by_target if key in state.xids]
    if resolved_keys:
        updates: list[dict[str, Any]] = []
        for key in resolved_keys:
            target_id = state.xids[key]
            for part_id, _part_xid, _owner_xid in state.pending_by_target.pop(key):
                updates.append({"id": part_id, "def_item_id": target_id})
        if updates:
            session.execute(update(Part), updates)
            wrote_anything = True

    total_bytes = max(state.reader.size, 1)
    byte_ratio = min(1.0, state.reader.bytes_read / total_bytes)
    if byte_ratio >= 0.999:
        progress = 99
    else:
        progress = min(95, int(byte_ratio * 95))
    progress = max(state.last_progress, progress)
    state.last_progress = progress

    session.execute(
        update(ImportJob)
        .where(ImportJob.id == state.job_id)
        .values(
            progress=progress,
            stats_json={
                "phase": "items",
                "table_counts": dict(state.table_counts),
                "processed_items": state.processed_items,
                "processed_parts": state.processed_parts,
                "bytes_read": state.reader.bytes_read,
                "total_bytes": state.reader.size,
                "last_batch_wrote": wrote_anything,
            },
        )
    )
    session.commit()
    if state.progress_callback is not None:
        state.progress_callback(progress, "items")


def _finalize_pending(state: _XmlImportState) -> None:
    """最终 flush 后仍未解析的 defXid 即缺失目标（保留 NULL 边并计为悬空边）。"""
    for def_xid, entries in list(state.pending_by_target.items()):
        for _part_id, part_xid, owner_xid in entries:
            state.add_dangling(
                reason="missing_target",
                part_external_xid=part_xid,
                owner_external_xid=owner_xid,
                def_external_xid=def_xid,
            )
    state.pending_by_target.clear()


def _build_warnings(state: _XmlImportState) -> None:
    if state.rvf_binary_items:
        xids = [entry["external_xid"] for entry in state.rvf_binary_items]
        shown = ", ".join(xids[:MAX_WARNING_XIDS])
        if len(xids) > MAX_WARNING_XIDS:
            shown += f", ... (+{len(xids) - MAX_WARNING_XIDS} more)"
        state.warn_once(
            f"{len(xids)} item(s) have a <Binary>-only <Description> without usable <Plain> "
            f"(RVF binary): desc_format='rvf_binary', desc_plain=NULL ({shown})."
        )
    if state.invalid_base64_xids:
        shown = ", ".join(state.invalid_base64_xids[:MAX_WARNING_XIDS])
        if len(state.invalid_base64_xids) > MAX_WARNING_XIDS:
            shown += f", ... (+{len(state.invalid_base64_xids) - MAX_WARNING_XIDS} more)"
        state.warn_once(
            f"{len(state.invalid_base64_xids)} RVF binary payload(s) could not be decoded as base64: {shown}."
        )
    if state.empty_plain_count:
        state.warn_once(
            f"{state.empty_plain_count} item(s) had an empty <Plain> description without <Binary>; "
            "desc_format='none' and desc_plain=NULL."
        )
    if state.unknown_status_count:
        state.warn_once(
            f"{state.unknown_status_count} item(s) had an unknown status value; defaulted to 'InWork'."
        )
    if state.unknown_attribute_count:
        state.warn_once(
            f"{state.unknown_attribute_count} attribute value(s) referenced an AttributeType not defined "
            "in <Meta>/<AttributeTypes>; raw values were kept as strings."
        )
    if state.attribute_conversion_errors:
        state.warn_once(
            f"{state.attribute_conversion_errors} attribute value(s) could not be converted to their "
            "declared dataType; raw values were kept as strings."
        )
    if state.invalid_sort_order_count:
        state.warn_once(
            f"{state.invalid_sort_order_count} <Part> sortOrder value(s) were not integers; defaulted to 0."
        )
    if state.part_owner_type_mismatch:
        state.warn_once(
            f"{state.part_owner_type_mismatch} <Part>(s) used a PartType whose ownerTypeSid does not match "
            "the owning Item's type."
        )
    if state.dangling_count:
        state.warn_once(
            f"{state.dangling_count} dangling part edge(s) detected during XML import "
            f"({len(state.dangling_samples)} sample(s) recorded)."
        )


# ---------------------------------------------------------------------------
# 幂等辅助
# ---------------------------------------------------------------------------
def _find_existing_xml_import(session: Session, *, sha256: str) -> Workspace | None:
    workspaces = session.scalars(
        select(Workspace).where(Workspace.source_type == SourceType.XML)
    ).all()
    for ws in workspaces:
        metadata = ws.metadata_json if isinstance(ws.metadata_json, dict) else {}
        info = metadata.get("import") if isinstance(metadata.get("import"), dict) else {}
        if info.get("format") == "xml" and info.get("sha256") == sha256:
            return ws
    return None


def _record_idempotent_xml_import(
    session: Session,
    *,
    existing: Workspace,
    original_filename: str,
    sha256: str,
    started_at: float,
) -> dict[str, Any]:
    hint = (
        f"XML file with SHA-256 {sha256[:12]}... was already imported into workspace "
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
            "source_type": "xml",
            "model_exchange_version": None,
            "generator": None,
            "export_date": None,
            "export_config": {
                "include_plain_descriptions": None,
                "include_binary_descriptions": None,
                "include_parts": None,
                "include_meta_model": None,
                "raw": {},
            },
            "table_counts": {key: (1 if key == "workspaces" else 0) for key in TABLE_COUNT_KEYS},
            "rvf_binary_count": 0,
            "rvf_binary_items": [],
            "mixed_description_count": 0,
            "libraries_auto_created": 0,
            "dangling_edge_count": 0,
            "dangling_edge_samples": [],
            "warnings": [],
        }
    job_id = uuid.uuid4()
    warnings = list(summary.get("warnings") or [])
    if hint not in warnings:
        warnings.append(hint)
    now = _utcnow()
    job = ImportJob(
        id=job_id,
        workspace_id=existing.id,
        source_type=SourceType.XML,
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
            "source_type": "xml",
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


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def _parse_stream(state: _XmlImportState, source_path: Path) -> None:
    """使用 lxml.etree.iterparse 流式解析整个文档。"""
    meta_child_tags = {
        "ObjType": "ObjType",
        "ItemType": "ItemType",
        "PartType": "PartType",
        "AttributeType": "AttributeType",
        "TypeAttribute": "TypeAttribute",
        "Library": "Library",
    }
    reader = state.reader
    context = etree.iterparse(
        reader,
        events=("start", "end"),
        recover=False,
        huge_tree=True,
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        remove_comments=True,
        remove_pis=True,
    )
    try:
        for event_name, elem in context:
            local = _local(elem.tag)
            if not local:
                continue
            if event_name == "start":
                if not state.root_seen:
                    if local != "ModelExchange":
                        raise XmlImportError(
                            "invalid_xml_root",
                            f"Expected root element <ModelExchange>, got <{local}>.",
                            400,
                            details={"root": local},
                        )
                    state.root_seen = True
                    state.root_version = _as_str(elem.attrib.get("version"))
                    state.root_generator = _as_str(elem.attrib.get("generator"))
                    state.root_attributes = {str(k): str(v) for k, v in elem.attrib.items()}
                continue

            # end events
            if local == "Info":
                _handle_info(state, elem)
                _clear_element(elem)
            elif local == "Meta":
                state.saw_meta = True
                _handle_meta_end(state)
                _clear_element(elem)
            elif local == "Items":
                state.saw_items = True
                _clear_element(elem)
            elif local == "Item":
                _handle_item(state, elem)
                _clear_element(elem)
            elif local in meta_child_tags:
                _handle_meta_raw(state, kind=meta_child_tags[local], elem=elem)
                _clear_element(elem)
    finally:
        try:
            context.close()
        except Exception:  # noqa: BLE001
            pass


def import_model_exchange_xml(
    *,
    source_path: Path,
    original_filename: str,
    database_url: str,
    workspace_name: str | None = None,
    chunk_size: int = CHUNK_SIZE,
    rvf_store_dir: Path | None = None,
    progress_callback: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """流式导入 ModelExchange XML，返回统计摘要字典。"""
    started_at = time.perf_counter()
    source_path = Path(source_path)
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    if source_path.suffix.lower() not in ALLOWED_XML_EXTENSIONS:
        raise XmlImportError(
            "invalid_file_extension",
            f"Unsupported file extension: {source_path.suffix!r}.",
            400,
            details={"allowed_extensions": sorted(ALLOWED_XML_EXTENSIONS)},
        )
    if not source_path.exists() or source_path.stat().st_size == 0:
        raise XmlImportError("invalid_xml", "XML file is missing or empty.", 400)

    sha256 = _sha256_file(source_path)

    engine = None
    session: Session | None = None
    ws_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    job_started_at = _utcnow()
    reader: _CountingReader | None = None
    rvf_workspace_dir: Path | None = None
    state: _XmlImportState | None = None

    try:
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
            raise XmlImportError(
                "import_failed", f"Unable to connect to target database: {exc}", 500
            ) from exc

        # 幂等检测
        existing = _find_existing_xml_import(session, sha256=sha256)
        if existing is not None:
            return _record_idempotent_xml_import(
                session,
                existing=existing,
                original_filename=original_filename,
                sha256=sha256,
                started_at=started_at,
            )

        # 创建 workspace 与 import job
        ws_id = uuid.uuid4()
        chosen_name = (workspace_name or "").strip() or Path(original_filename).stem or "Imported XML"
        chosen_name = chosen_name[:200]
        workspace = Workspace(
            id=ws_id,
            name=chosen_name,
            source_type=SourceType.XML,
            schema_version="1",
            metadata_json={},
        )
        job_id = uuid.uuid4()
        job_started_at = _utcnow()
        job = ImportJob(
            id=job_id,
            workspace_id=ws_id,
            source_type=SourceType.XML,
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
            raise XmlImportError(
                "import_failed",
                "Unable to initialize the target database; verify that Alembic migrations were applied.",
                500,
                details={"reason": str(exc)[:300]},
            ) from exc

        if rvf_store_dir is not None:
            rvf_store_dir = Path(rvf_store_dir)
            rvf_workspace_dir = rvf_store_dir / str(ws_id)

        reader = _CountingReader(source_path)
        state = _XmlImportState(
            workspace_id=ws_id,
            session=session,
            job_id=job_id,
            chunk_size=chunk_size,
            rvf_store_dir=rvf_store_dir,
            progress_callback=progress_callback,
            reader=reader,
            started_at=started_at,
        )
        state.table_counts["workspaces"] = 1

        try:
            _parse_stream(state, source_path)
        except etree.XMLSyntaxError as exc:
            raise XmlImportError(
                "invalid_xml",
                f"XML is malformed: {exc}",
                400,
                details={"reason": str(exc)[:300]},
            ) from exc

        if not state.root_seen:
            raise XmlImportError("invalid_xml", "XML document has no root element.", 400)
        if not state.meta_inserted and not state.saw_items:
            raise XmlImportError(
                "empty_model_exchange",
                "XML document contains neither a <Meta> nor an <Items> section.",
                400,
            )

        # 尾部刷新与悬空边结算
        _flush(state)
        _finalize_pending(state)
        _build_warnings(state)

        summary: dict[str, Any] = {
            "job_id": str(job_id),
            "workspace_id": str(ws_id),
            "workspace_name": chosen_name,
            "filename": original_filename,
            "sha256": sha256,
            "source_type": "xml",
            "idempotent": False,
            "idempotent_hint": None,
            "model_exchange_version": state.root_version,
            "generator": state.root_generator,
            "export_date": state.export_date,
            "export_config": state.export_config,
            "table_counts": state.table_counts,
            "rvf_binary_count": len(state.rvf_binary_items),
            "rvf_binary_items": state.rvf_binary_items,
            "mixed_description_count": state.mixed_description_count,
            "libraries_auto_created": state.libraries_auto_created,
            "dangling_edge_count": state.dangling_count,
            "dangling_edge_samples": state.dangling_samples,
            "warnings": state.warnings,
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
        }

        workspace.metadata_json = {
            "modelExchange": {
                "version": state.root_version,
                "generator": state.root_generator,
                "rootAttributes": state.root_attributes,
                "info": state.info_raw,
                "exportConfig": state.export_config,
                "exportDate": state.export_date,
                "exportedItem": state.info_raw.get("ExportedItem")
                or state.info_raw.get("ExportedItems"),
            },
            "import": {
                "format": "xml",
                "filename": original_filename,
                "sha256": sha256,
                "imported_at": _utcnow().isoformat(),
                "result": summary,
            },
        }
        job_obj = session.get(ImportJob, job_id)
        if job_obj is None:  # pragma: no cover - 初始已写入
            job_obj = job
        job_obj.status = ImportJobStatus.SUCCEEDED
        job_obj.progress = 100
        job_obj.stats_json = summary
        job_obj.warnings_json = state.warnings
        job_obj.finished_at = _utcnow()
        session.commit()
        return summary
    except Exception as exc:  # noqa: BLE001
        logger.exception("ModelExchange XML import failed for workspace %s", ws_id)
        failed_job_id: str | None = None
        if session is not None and ws_id is not None:
            try:
                session.rollback()
                session.execute(delete(Workspace).where(Workspace.id == ws_id))
                session.commit()
                failed_job = ImportJob(
                    source_type=SourceType.XML,
                    filename=original_filename,
                    status=ImportJobStatus.FAILED,
                    progress=state.last_progress if state is not None else 0,
                    error_message=str(exc)[:2000],
                    stats_json={
                        "phase": "failed",
                        "table_counts": dict(state.table_counts) if state is not None else {},
                        "processed_items": state.processed_items if state is not None else 0,
                        "processed_parts": state.processed_parts if state is not None else 0,
                    },
                    started_at=job_started_at,
                    finished_at=_utcnow(),
                )
                session.add(failed_job)
                session.commit()
                failed_job_id = str(failed_job.id)
            except Exception:  # noqa: BLE001
                logger.exception("Failed to record failed XML import job")
                session.rollback()
        if rvf_workspace_dir is not None and rvf_workspace_dir.exists():
            try:
                shutil.rmtree(rvf_workspace_dir, ignore_errors=True)
            except Exception:  # noqa: BLE001
                pass
        if isinstance(exc, XmlImportError):
            details = dict(exc.details or {}) if isinstance(exc.details, dict) else {}
            if failed_job_id:
                details["job_id"] = failed_job_id
            raise XmlImportError(exc.code, exc.message, exc.status_code, details or None) from exc
        details = {"job_id": failed_job_id} if failed_job_id else None
        raise XmlImportError(
            "import_failed",
            "ModelExchange XML import failed; see import job for details.",
            400,
            details,
        ) from exc
    finally:
        if reader is not None:
            reader.close()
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
