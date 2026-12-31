"""TASK-007 验收：ModelExchange XML 流式导入器（lxml.etree.iterparse）与 RVF 告警标记。"""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.services.importer.sw_xml_importer import import_model_exchange_xml

API_MIGRATIONS = Path(__file__).resolve().parents[1] / "app" / "migrations"
IMPORT_URL = "/api/v1/workspaces/import/xml"

VALID_B64 = base64.b64encode(b"SYNTH-RVF-PAYLOAD").decode("ascii")
INVALID_B64 = "@@@not-base64@@@"

MIN_META = """
  <Meta>
    <ObjTypes>
      <ObjType sid="T" name="Type T" description="Type T description." />
    </ObjTypes>
    <ItemTypes>
      <ItemType sid="T" name="Type T" description="Type T description." />
    </ItemTypes>
    <PartTypes>
      <PartType sid="PT" name="link" ownerTypeSid="T" defObjTypeSid="T" multiplicity="0..*" isReference="false" description="link" />
    </PartTypes>
    <AttributeTypes />
  </Meta>
"""


def _wrap(meta: str = "", items: str = "", info: str | None = None, root_attrs: str = 'version="1.0" generator="pytest"') -> str:
    if info is None:
        info = """
  <Info>
    <Name>Unit Test Workspace</Name>
    <ExportDate>2026-02-02T00:00:00Z</ExportDate>
    <ExportConfig>
      <IncludePlainDescriptionsValue>True</IncludePlainDescriptionsValue>
      <IncludeBinaryDescriptionsValue>True</IncludeBinaryDescriptionsValue>
      <IncludePartsValue>True</IncludePartsValue>
      <IncludeMetaModelValue>True</IncludeMetaModelValue>
    </ExportConfig>
  </Info>
"""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<ModelExchange {root_attrs}>{info}{meta}<Items>{items}</Items></ModelExchange>\n"
    )


def _item(
    xid: str,
    *,
    type_sid: str = "T",
    name: str | None = None,
    description: str = "",
    parts: str = "",
    extra_attrs: str = "",
    status: str = "Released",
    library: str | None = None,
) -> str:
    lib_attr = f' library="{library}"' if library is not None else ""
    return (
        f'<Item xid="{xid}" typeSid="{type_sid}" name="{name or xid}" version="1" versionNum="1" '
        f'status="{status}" isLatest="true"{lib_attr}>'
        f"{description}"
        f"{extra_attrs}"
        f"{'<Parts>' + parts + '</Parts>' if parts else ''}"
        f"</Item>"
    )


def _part(xid: str, def_xid: str | None, *, part_type: str = "PT", sort_order: int = 0) -> str:
    def_attr = f' defXid="{def_xid}"' if def_xid is not None else ""
    return f'<Part xid="{xid}" partTypeSid="{part_type}"{def_attr} sortOrder="{sort_order}" />'


def _write(tmp_path: Path, content: str, name: str = "sample.xml") -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def _upload(client, *, filename: str, content: bytes, workspace_name: str | None = None):
    data: dict[str, str] = {}
    if workspace_name is not None:
        data["workspace_name"] = workspace_name
    return client.post(
        IMPORT_URL,
        files={"file": (filename, content, "application/xml")},
        data=data,
    )


def _assert_error(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == code
    return body["error"]


def _migrate(db_path: Path) -> str:
    cfg = Config()
    cfg.set_main_option("script_location", str(API_MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")
    return f"sqlite:///{db_path.as_posix()}"


def _run_direct(
    tmp_path: Path,
    xml_text: str,
    *,
    chunk_size: int = 1000,
    rvf: bool = True,
    progress_callback=None,
    db_name: str = "direct.db",
):
    db_path = tmp_path / db_name
    database_url = _migrate(db_path)
    source = _write(tmp_path, xml_text)
    rvf_dir = tmp_path / "rvf" if rvf else None
    summary = import_model_exchange_xml(
        source_path=source,
        original_filename=source.name,
        database_url=database_url,
        chunk_size=chunk_size,
        rvf_store_dir=rvf_dir,
        progress_callback=progress_callback,
    )
    return summary, db_path


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# 合成夹具端到端（HTTP 路由）
# ---------------------------------------------------------------------------
def test_import_synthetic_xml_end_to_end_via_api(migrated_client, synthetic_demo_dir):
    client, db_path = migrated_client
    xml_path = synthetic_demo_dir / "model_exchange_demo.xml"
    content = xml_path.read_bytes()

    resp = _upload(client, filename="model_exchange_demo.xml", content=content)
    assert resp.status_code == 201, resp.text
    summary = resp.json()

    assert summary["source_type"] == "xml"
    assert summary["idempotent"] is False
    assert summary["sha256"] == hashlib.sha256(content).hexdigest()
    assert summary["model_exchange_version"] == "1.0"
    assert summary["generator"] == "webtest-synthetic-fixture"
    assert summary["export_date"] == "2026-01-01T00:00:00Z"
    config = summary["export_config"]
    assert config["include_plain_descriptions"] is True
    assert config["include_binary_descriptions"] is True
    assert config["include_parts"] is True
    assert config["include_meta_model"] is True
    assert config["raw"]["IncludePlainDescriptionsValue"] == "True"
    assert summary["table_counts"] == {
        "workspaces": 1,
        "meta_obj_types": 10,
        "meta_item_types": 10,
        "meta_part_types": 8,
        "meta_attribute_types": 5,
        "meta_type_attributes": 0,
        "libraries": 2,
        "items": 48,
        "parts": 49,
    }
    assert summary["dangling_edge_count"] == 0
    assert summary["dangling_edge_samples"] == []
    assert summary["libraries_auto_created"] == 2

    # --- RVF：2 条仅 <Binary> 无 <Plain> 的样例 ---
    assert summary["rvf_binary_count"] == 2
    rvf_items = summary["rvf_binary_items"]
    assert [entry["external_xid"] for entry in rvf_items] == ["xid-sg-005", "xid-ep-004"]
    workspace_id = summary["workspace_id"]
    for entry in rvf_items:
        assert entry["base64_valid"] is True
        assert entry["payload_bytes"] > 0
        assert entry["desc_raw_ref"] == f"rvf/{workspace_id}/{entry['external_xid']}.rvf.b64"

    warnings = summary["warnings"]
    rvf_warning = next((w for w in warnings if "RVF binary" in w), None)
    assert rvf_warning is not None, warnings
    assert "2 item(s)" in rvf_warning
    assert "xid-sg-005" in rvf_warning and "xid-ep-004" in rvf_warning
    assert "desc_plain=NULL" in rvf_warning

    # RVF 原始 base64 负载落盘，内容与 XML 中一致
    import xml.etree.ElementTree as ET

    root = ET.fromstring(content)
    payload_by_xid = {}
    for item_el in root.findall("./Items/Item"):
        binary = item_el.find("./Description/Binary")
        if binary is not None:
            payload_by_xid[item_el.attrib["xid"]] = (binary.text or "").strip()
    assert set(payload_by_xid) == {"xid-sg-005", "xid-ep-004"}
    for entry in rvf_items:
        stored = db_path.parent / "data" / entry["desc_raw_ref"]
        assert stored.exists(), stored
        text = stored.read_text(encoding="utf-8")
        assert text == payload_by_xid[entry["external_xid"]]
        assert hashlib.sha256(text.encode("utf-8")).hexdigest() == entry["payload_sha256"]

    conn = _connect(db_path)
    try:
        # 2 条 RVF：desc_plain 必为 NULL，且全库不存在空字符串冒充已解析
        rvf_rows = conn.execute(
            "SELECT external_xid, desc_format, desc_plain, desc_raw_ref FROM items "
            "WHERE desc_format = 'rvf_binary' ORDER BY external_xid"
        ).fetchall()
        assert [row["external_xid"] for row in rvf_rows] == ["xid-ep-004", "xid-sg-005"]
        assert all(row["desc_plain"] is None for row in rvf_rows)
        assert all(row["desc_raw_ref"] for row in rvf_rows)
        assert conn.execute("SELECT COUNT(*) FROM items WHERE desc_plain = ''").fetchone()[0] == 0
        plain_rows = conn.execute(
            "SELECT COUNT(*) FROM items WHERE desc_format = 'plain' AND desc_plain IS NOT NULL AND TRIM(desc_plain) <> ''"
        ).fetchone()[0]
        assert plain_rows == 46

        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 48
        assert conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0] == 49
        assert conn.execute("SELECT COUNT(*) FROM parts WHERE def_item_id IS NULL").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        library_names = sorted(row[0] for row in conn.execute("SELECT name FROM libraries"))
        assert library_names == ["lib-safety", "lib-soa"]

        # 属性类型转换：枚举保持字符串、int 转成整数
        hara_attrs = json.loads(
            conn.execute("SELECT attributes FROM items WHERE external_xid = 'xid-hara-001'").fetchone()[0]
        )
        assert hara_attrs == {"AT_SEVERITY": "S3"}
        vlan = conn.execute(
            "SELECT external_xid, attributes FROM items WHERE item_type_sid = 'VLAN' LIMIT 1"
        ).fetchone()
        assert vlan is not None
        vlan_attrs = json.loads(vlan["attributes"])
        assert isinstance(vlan_attrs["AT_VLAN_ID"], int)

        # 追溯链路 HARA → SG → FSC → FSR → ECU 可达
        rows = conn.execute(
            """
            WITH RECURSIVE reach(xid, depth) AS (
                SELECT external_xid, 0 FROM items WHERE external_xid = 'xid-hara-001'
                UNION
                SELECT d.external_xid, r.depth + 1
                FROM reach r
                JOIN items o ON o.external_xid = r.xid
                JOIN parts p ON p.owner_item_id = o.id
                JOIN items d ON d.id = p.def_item_id
                WHERE r.depth < 6
            )
            SELECT DISTINCT xid FROM reach
            """
        ).fetchall()
        reached = {row["xid"] for row in rows}
        assert any(xid.startswith("xid-ecu-") for xid in reached)

        # import_jobs 与 workspace 元数据
        job = conn.execute("SELECT status, progress, warnings_json FROM import_jobs").fetchone()
        assert job["status"] == "succeeded"
        assert job["progress"] == 100
        assert "RVF binary" in json.loads(job["warnings_json"])[-1] or any(
            "RVF binary" in w for w in json.loads(job["warnings_json"])
        )
        ws_meta = json.loads(
            conn.execute("SELECT metadata_json FROM workspaces").fetchone()[0]
        )
        assert ws_meta["modelExchange"]["exportConfig"]["raw"]["IncludePlainDescriptionsValue"] == "True"
        assert ws_meta["modelExchange"]["exportDate"] == "2026-01-01T00:00:00Z"
        assert ws_meta["import"]["format"] == "xml"
        assert ws_meta["import"]["sha256"] == summary["sha256"]
    finally:
        conn.close()


def test_import_xml_is_idempotent(migrated_client, synthetic_demo_dir):
    client, db_path = migrated_client
    content = (synthetic_demo_dir / "model_exchange_demo.xml").read_bytes()

    first = _upload(client, filename="model_exchange_demo.xml", content=content)
    assert first.status_code == 201, first.text
    first_body = first.json()

    second = _upload(client, filename="model_exchange_demo.xml", content=content)
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert second_body["idempotent"] is True
    assert second_body["workspace_id"] == first_body["workspace_id"]
    assert second_body["job_id"] != first_body["job_id"]
    assert second_body["sha256"] == first_body["sha256"]
    assert second_body["rvf_binary_count"] == 2
    assert second_body["table_counts"]["items"] == 48
    assert second_body["idempotent_hint"] and first_body["sha256"][:12] in second_body["idempotent_hint"]
    assert any("already imported" in w for w in second_body["warnings"])

    conn = _connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 48
        assert conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0] == 49
        jobs = conn.execute("SELECT status, progress FROM import_jobs ORDER BY started_at").fetchall()
        assert len(jobs) == 2
        assert all(row["status"] == "succeeded" and row["progress"] == 100 for row in jobs)
        workspace_id = first_body["workspace_id"]
        rvf_files = sorted((db_path.parent / "data" / "rvf" / workspace_id).glob("*.rvf.b64"))
        assert [f.name for f in rvf_files] == ["xid-ep-004.rvf.b64", "xid-sg-005.rvf.b64"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Description 规则矩阵（Binary-only / Plain / 混合 / 空）
# ---------------------------------------------------------------------------
def test_description_matrix_rvf_marking_and_warning(tmp_path):
    binary_only = f'<Description><Binary encoding="base64">{VALID_B64}</Binary></Description>'
    plain_only = "<Description><Plain>Plain text description.</Plain></Description>"
    mixed = (
        f'<Description><Plain>Mixed prefers plain.</Plain>'
        f'<Binary encoding="base64">{VALID_B64}</Binary></Description>'
    )
    none_desc = "<Description />"
    empty_plain = "<Description><Plain>   </Plain></Description>"
    empty_plain_with_binary = (
        f'<Description><Plain></Plain><Binary encoding="base64">{VALID_B64}</Binary></Description>'
    )
    invalid_binary = '<Description><Binary encoding="base64">@@@not-base64@@@</Binary></Description>'

    items = "".join(
        [
            _item("xid-bin-only", description=binary_only),
            _item("xid-plain", description=plain_only),
            _item("xid-mixed", description=mixed),
            _item("xid-none", description=none_desc),
            _item("xid-empty-plain", description=empty_plain),
            _item("xid-empty-plain-binary", description=empty_plain_with_binary),
            _item("xid-invalid-b64", description=invalid_binary),
        ]
    )
    xml_text = _wrap(MIN_META, items)
    summary, db_path = _run_direct(tmp_path, xml_text, chunk_size=2)

    assert summary["table_counts"]["items"] == 7
    assert summary["rvf_binary_count"] == 3
    rvf_by_xid = {entry["external_xid"]: entry for entry in summary["rvf_binary_items"]}
    assert set(rvf_by_xid) == {"xid-bin-only", "xid-empty-plain-binary", "xid-invalid-b64"}
    assert rvf_by_xid["xid-bin-only"]["base64_valid"] is True
    assert rvf_by_xid["xid-invalid-b64"]["base64_valid"] is False
    assert summary["mixed_description_count"] == 1

    warnings = summary["warnings"]
    assert any("3 item(s)" in w and "RVF binary" in w for w in warnings)
    assert any("1 RVF binary payload(s) could not be decoded" in w and "xid-invalid-b64" in w for w in warnings)
    assert any("1 item(s) had an empty <Plain> description without <Binary>" in w for w in warnings)

    conn = _connect(db_path)
    try:
        rows = {
            row["external_xid"]: row
            for row in conn.execute(
                "SELECT external_xid, desc_format, desc_plain, desc_raw_ref FROM items"
            ).fetchall()
        }
        assert rows["xid-bin-only"]["desc_format"] == "rvf_binary"
        assert rows["xid-bin-only"]["desc_plain"] is None
        assert rows["xid-bin-only"]["desc_raw_ref"]
        assert rows["xid-empty-plain-binary"]["desc_format"] == "rvf_binary"
        assert rows["xid-empty-plain-binary"]["desc_plain"] is None
        assert rows["xid-invalid-b64"]["desc_format"] == "rvf_binary"
        assert rows["xid-invalid-b64"]["desc_plain"] is None
        assert rows["xid-invalid-b64"]["desc_raw_ref"]

        assert rows["xid-plain"]["desc_format"] == "plain"
        assert rows["xid-plain"]["desc_plain"] == "Plain text description."
        assert rows["xid-mixed"]["desc_format"] == "plain"
        assert rows["xid-mixed"]["desc_plain"] == "Mixed prefers plain."
        assert rows["xid-mixed"]["desc_raw_ref"]  # 原始二进制仍保留引用
        assert rows["xid-none"]["desc_format"] == "none"
        assert rows["xid-none"]["desc_plain"] is None
        assert rows["xid-empty-plain"]["desc_format"] == "none"
        assert rows["xid-empty-plain"]["desc_plain"] is None
        assert conn.execute("SELECT COUNT(*) FROM items WHERE desc_plain = ''").fetchone()[0] == 0
    finally:
        conn.close()

    rvf_dir = tmp_path / "rvf" / summary["workspace_id"]
    assert sorted(p.name for p in rvf_dir.glob("*.rvf.b64")) == [
        "xid-bin-only.rvf.b64",
        "xid-empty-plain-binary.rvf.b64",
        "xid-invalid-b64.rvf.b64",
        "xid-mixed.rvf.b64",
    ]
    assert (rvf_dir / "xid-bin-only.rvf.b64").read_text(encoding="utf-8") == VALID_B64


# ---------------------------------------------------------------------------
# 前向/后向/自引用边、悬空边与分块流式
# ---------------------------------------------------------------------------
def test_forward_backward_self_reference_and_dangling_edges(tmp_path):
    item_a = _item(
        "xid-a",
        description="<Description><Plain>A</Plain></Description>",
        parts="".join([_part("p1", "xid-b")]),  # 前向引用：B 尚未出现
    )
    item_b = _item(
        "xid-b",
        description="<Description><Plain>B</Plain></Description>",
        parts="".join(
            [
                _part("p2", "xid-a"),  # 后向引用
                _part("p3", "xid-b"),  # 自引用
                _part("p4", None),  # null_target
                _part("p5", "xid-ghost"),  # missing_target（永不出现）
            ]
        ),
    )
    xml_text = _wrap(MIN_META, item_a + item_b)
    summary, db_path = _run_direct(tmp_path, xml_text, chunk_size=1)

    assert summary["table_counts"]["items"] == 2
    assert summary["table_counts"]["parts"] == 5
    assert summary["dangling_edge_count"] == 2
    samples = {sample["part_external_xid"]: sample for sample in summary["dangling_edge_samples"]}
    assert samples["p4"]["reason"] == "null_target"
    assert samples["p4"]["def_external_xid"] is None
    assert samples["p5"]["reason"] == "missing_target"
    assert samples["p5"]["def_external_xid"] == "xid-ghost"
    assert samples["p5"]["owner_external_xid"] == "xid-b"
    assert any("2 dangling part edge(s)" in w for w in summary["warnings"])

    conn = _connect(db_path)
    try:
        rows = {}
        for row in conn.execute(
            "SELECT p.external_xid AS part_xid, o.external_xid AS owner_xid, d.external_xid AS def_xid "
            "FROM parts p JOIN items o ON o.id = p.owner_item_id "
            "LEFT JOIN items d ON d.id = p.def_item_id"
        ).fetchall():
            rows[row["part_xid"]] = (row["owner_xid"], row["def_xid"])
        assert rows == {
            "p1": ("xid-a", "xid-b"),
            "p2": ("xid-b", "xid-a"),
            "p3": ("xid-b", "xid-b"),
            "p4": ("xid-b", None),
            "p5": ("xid-b", None),
        }
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_chunked_streaming_progress_is_monotonic(tmp_path):
    parts = []
    for index in range(24):
        parts.append(_part(f"p-{index:02d}", f"xid-item-{index + 1:02d}"))
    items = []
    for index in range(25):
        items.append(
            _item(
                f"xid-item-{index:02d}",
                description=f"<Description><Plain>Item {index}</Plain></Description>",
                parts="".join(parts) if index == 0 else "",
            )
        )
    xml_text = _wrap(MIN_META, "".join(items))

    events: list[tuple[int, str]] = []

    def on_progress(progress: int, phase: str) -> None:
        events.append((progress, phase))

    summary, db_path = _run_direct(tmp_path, xml_text, chunk_size=4, progress_callback=on_progress)

    assert summary["table_counts"]["items"] == 25
    assert summary["table_counts"]["parts"] == 24
    assert summary["dangling_edge_count"] == 0
    progress_values = [p for p, _ in events]
    assert len(events) >= 6  # ceil(25/4) 批 + 尾部刷新
    assert progress_values == sorted(progress_values)
    assert all(0 <= p <= 99 for p in progress_values)

    conn = _connect(db_path)
    try:
        linked = conn.execute(
            "SELECT COUNT(*) FROM parts WHERE def_item_id IS NOT NULL"
        ).fetchone()[0]
        assert linked == 24
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 命名空间、库、TypeAttributes 与数据类型转换
# ---------------------------------------------------------------------------
def test_namespace_libraries_type_attributes_and_data_conversion(tmp_path):
    ns = 'xmlns="urn:webtest:model-exchange"'
    meta = """
  <Meta>
    <ObjTypes>
      <ObjType sid="T" name="Type T" />
    </ObjTypes>
    <ItemTypes>
      <ItemType sid="T" name="Type T" />
    </ItemTypes>
    <PartTypes>
      <PartType sid="PT" name="link" ownerTypeSid="T" defObjTypeSid="T" multiplicity="0..*" isReference="false" />
    </PartTypes>
    <AttributeTypes>
      <AttributeType sid="AT_NUM" name="Number" dataType="int" isMultivalue="false" defaultValue="7" />
      <AttributeType sid="AT_FLAGS" name="Flags" dataType="enum" isMultivalue="true" defaultValue="A">
        <EnumValues>
          <EnumValue>A</EnumValue>
          <EnumValue>B</EnumValue>
        </EnumValues>
      </AttributeType>
      <AttributeType sid="AT_LABEL" name="Label" dataType="string" isMultivalue="false" />
    </AttributeTypes>
    <TypeAttributes>
      <TypeAttribute bindType="item" ownerTypeSid="T" attributeTypeSid="AT_NUM" isRequired="true" isPrimary="false" sortOrder="3" />
    </TypeAttributes>
    <Libraries>
      <Library id="lib-a" name="Library A" description="Explicit library." />
    </Libraries>
  </Meta>
"""
    item_one = _item(
        "xid-1",
        library="lib-a",
        description="<Description><Plain>One</Plain></Description>",
        extra_attrs=(
            '<Attributes>'
            '<Attribute sid="AT_NUM" value="42" />'
            '<Attribute sid="AT_FLAGS" value=\'["A", "B"]\' />'
            '<Attribute sid="AT_LABEL" value="hello" />'
            '<Attribute sid="AT_UNKNOWN" value="raw" />'
            "</Attributes>"
        ),
        parts=_part("p-1", "xid-2"),
    )
    item_two = _item(
        "xid-2",
        library="lib-b",
        description="<Description><Plain>Two</Plain></Description>",
    )
    xml_text = _wrap(meta, item_one + item_two, root_attrs=f'{ns} version="1.2" generator="ns-test"')

    summary, db_path = _run_direct(tmp_path, xml_text)

    assert summary["model_exchange_version"] == "1.2"
    assert summary["generator"] == "ns-test"
    assert summary["table_counts"]["meta_attribute_types"] == 3
    assert summary["table_counts"]["meta_type_attributes"] == 1
    assert summary["table_counts"]["libraries"] == 2
    assert summary["libraries_auto_created"] == 1
    assert summary["table_counts"]["items"] == 2
    assert summary["table_counts"]["parts"] == 1
    assert summary["dangling_edge_count"] == 0
    assert any("1 attribute value(s) referenced an AttributeType not defined" in w for w in summary["warnings"])

    conn = _connect(db_path)
    try:
        attrs = {
            row["external_xid"]: json.loads(row["attributes"])
            for row in conn.execute("SELECT external_xid, attributes FROM items").fetchall()
        }
        assert attrs["xid-1"] == {
            "AT_NUM": 42,
            "AT_FLAGS": ["A", "B"],
            "AT_LABEL": "hello",
            "AT_UNKNOWN": "raw",
        }
        libraries = {
            row["name"]: row["description"]
            for row in conn.execute("SELECT name, description FROM libraries").fetchall()
        }
        assert libraries == {"Library A": "Explicit library.", "lib-b": None}

        attribute = conn.execute(
            "SELECT data_type, enum_values, default_value, is_multivalue FROM meta_attribute_types "
            "WHERE sid IN ('AT_NUM', 'AT_FLAGS') ORDER BY sid"
        ).fetchall()
        assert attribute[0]["data_type"] == "enum"
        assert json.loads(attribute[0]["enum_values"]) == ["A", "B"]
        assert json.loads(attribute[0]["default_value"]) == "A"
        assert attribute[0]["is_multivalue"] == 1
        assert attribute[1]["data_type"] == "int"
        default_num = attribute[1]["default_value"]
        assert (json.loads(default_num) if isinstance(default_num, str) else default_num) == 7
        assert attribute[1]["is_multivalue"] == 0

        binding = conn.execute(
            "SELECT bind_type, owner_type_sid, attribute_type_sid, is_required, is_primary, sort_order "
            "FROM meta_type_attributes"
        ).fetchone()
        assert tuple(binding) == ("item", "T", "AT_NUM", 1, 0, 3)

        lib_links = conn.execute(
            "SELECT i.external_xid, l.name FROM items i JOIN libraries l ON l.id = i.library_id ORDER BY i.external_xid"
        ).fetchall()
        assert [tuple(row) for row in lib_links] == [("xid-1", "Library A"), ("xid-2", "lib-b")]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 错误拦截、失败清理
# ---------------------------------------------------------------------------
def test_invalid_xml_and_validation_errors(migrated_client, tmp_path):
    client, db_path = migrated_client

    # 非法扩展名（未进入导入器，不产生 job/workspace）
    resp = _upload(client, filename="model.txt", content=b"<ModelExchange/>")
    error = _assert_error(resp, 400, "invalid_file_extension")
    assert error["details"]["allowed_extensions"] == [".xml"]

    # 空文件
    resp = _upload(client, filename="empty.xml", content=b"")
    _assert_error(resp, 400, "empty_upload")

    # 畸形 XML → failed job 记录且不留 workspace
    resp = _upload(client, filename="broken.xml", content=b"<ModelExchange><Items><Item")
    error = _assert_error(resp, 400, "invalid_xml")
    assert "job_id" in error["details"]

    # 根节点错误
    resp = _upload(client, filename="wrong_root.xml", content=b"<OtherRoot><Items/></OtherRoot>")
    error = _assert_error(resp, 400, "invalid_xml_root")
    assert error["details"]["root"] == "OtherRoot"

    # Items 早于 Meta
    early_items = _wrap("", _item("xid-1", description="<Description><Plain>x</Plain></Description>"))
    resp = _upload(client, filename="early_items.xml", content=early_items.encode("utf-8"))
    _assert_error(resp, 400, "missing_meta_section")

    # 未知 ItemType
    unknown_type = _wrap(MIN_META, _item("xid-1", type_sid="UNKNOWN"))
    resp = _upload(client, filename="unknown_type.xml", content=unknown_type.encode("utf-8"))
    error = _assert_error(resp, 400, "unknown_item_type")
    assert error["details"]["xid"] == "xid-1"
    assert error["details"]["type_sid"] == "UNKNOWN"
    assert "job_id" in error["details"]

    # 未知 PartType
    unknown_part = _wrap(MIN_META, _item("xid-1", parts=_part("p-1", "xid-1", part_type="PT_MISSING")))
    resp = _upload(client, filename="unknown_part.xml", content=unknown_part.encode("utf-8"))
    error = _assert_error(resp, 400, "unknown_part_type")
    assert error["details"]["part_type_sid"] == "PT_MISSING"

    # 重复 Item xid
    duplicate = _wrap(MIN_META, _item("xid-dup") + _item("xid-dup"))
    resp = _upload(client, filename="dup.xml", content=duplicate.encode("utf-8"))
    error = _assert_error(resp, 400, "duplicate_item_xid")
    assert error["details"]["xid"] == "xid-dup"

    # 元模型校验：PartType 引用未知 ownerTypeSid
    bad_meta = MIN_META.replace('ownerTypeSid="T"', 'ownerTypeSid="MISSING"')
    resp = _upload(client, filename="bad_meta.xml", content=_wrap(bad_meta, "").encode("utf-8"))
    error = _assert_error(resp, 400, "unknown_part_type_reference")
    assert error["details"]["owner_type_sid"] == "MISSING"

    # 元模型校验：重复 ObjType sid
    dup_meta = MIN_META.replace(
        '<ObjType sid="T" name="Type T" description="Type T description." />',
        '<ObjType sid="T" name="Type T" /><ObjType sid="T" name="Type T again" />',
    )
    resp = _upload(client, filename="dup_meta.xml", content=_wrap(dup_meta, "").encode("utf-8"))
    error = _assert_error(resp, 400, "duplicate_meta_sid")
    assert error["details"]["sid"] == "T"

    conn = _connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
        failed = conn.execute(
            "SELECT workspace_id, error_message, status FROM import_jobs WHERE status = 'failed'"
        ).fetchall()
        # 进入导入器后失败的 8 次（畸形 XML→重复元模型）均留下 failed job
        assert len(failed) == 8
        assert all(row["workspace_id"] is None for row in failed)
        assert all(row["error_message"] for row in failed)
        # 幂等/成功记录为 0
        assert conn.execute("SELECT COUNT(*) FROM import_jobs WHERE status = 'succeeded'").fetchone()[0] == 0
    finally:
        conn.close()


def test_midstream_failure_cleans_workspace_failed_job_and_rvf_files(tmp_path):
    db_path = tmp_path / "direct.db"
    database_url = _migrate(db_path)
    good_item = _item(
        "xid-good",
        description=f'<Description><Binary encoding="base64">{VALID_B64}</Binary></Description>',
    )
    bad_item = _item(
        "xid-bad",
        parts=_part("p-bad", "xid-good", part_type="PT_UNDEFINED"),
    )
    source = _write(tmp_path, _wrap(MIN_META, good_item + bad_item))
    rvf_dir = tmp_path / "rvf"

    try:
        import_model_exchange_xml(
            source_path=source,
            original_filename=source.name,
            database_url=database_url,
            rvf_store_dir=rvf_dir,
            chunk_size=1,
        )
    except Exception as exc:  # noqa: BLE001
        assert getattr(exc, "code", None) == "unknown_part_type"
    else:  # pragma: no cover
        raise AssertionError("import should have failed on unknown part type")

    conn = _connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM libraries").fetchone()[0] == 0
        failed = conn.execute(
            "SELECT status, workspace_id, error_message, progress FROM import_jobs"
        ).fetchall()
        assert len(failed) == 1
        assert failed[0]["status"] == "failed"
        assert failed[0]["workspace_id"] is None
        assert "PT_UNDEFINED" in failed[0]["error_message"]
    finally:
        conn.close()

    # RVF 已落盘的 workspace 目录随失败清理
    assert not list(rvf_dir.glob("*/*.rvf.b64"))
    assert not list(p for p in rvf_dir.iterdir() if p.is_dir()) if rvf_dir.exists() else True


def test_invalid_item_parent_type_and_sort_order_warnings(tmp_path):
    meta = """
  <Meta>
    <ObjTypes><ObjType sid="T" name="Type T" /></ObjTypes>
    <ItemTypes>
      <ItemType sid="T" name="Type T" />
      <ItemType sid="CHILD" name="Child" parentSid="MISSING_PARENT" />
    </ItemTypes>
    <PartTypes>
      <PartType sid="PT" name="link" ownerTypeSid="T" defObjTypeSid="T" multiplicity="0..*" isReference="false" />
    </PartTypes>
    <AttributeTypes />
  </Meta>
"""
    item = (
        '<Item xid="xid-1" typeSid="T" name="Item 1" version="1.2" versionNum="2" status="WeirdStatus" isLatest="false">'
        "<Description><Plain>Hello</Plain></Description>"
        f'<Parts>{_part("p-1", "xid-1", sort_order=0)}'
        '<Part xid="p-2" partTypeSid="PT" defXid="xid-1" sortOrder="not-a-number" /></Parts>'
        "</Item>"
    )
    xml_text = _wrap(meta, item)
    summary, db_path = _run_direct(tmp_path, xml_text)

    warnings = summary["warnings"]
    assert any("CHILD" in w and "MISSING_PARENT" in w for w in warnings)
    assert any("unknown status value" in w for w in warnings)
    assert any("sortOrder value(s) were not integers" in w for w in warnings)

    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT version_label, version_num, status, is_latest, is_frozen FROM items WHERE external_xid = 'xid-1'"
        ).fetchone()
        assert tuple(row) == ("1.2", 2, "InWork", 0, 0)
        child = conn.execute("SELECT parent_sid FROM meta_item_types WHERE sid = 'CHILD'").fetchone()
        assert child["parent_sid"] is None
        sort_orders = [r[0] for r in conn.execute("SELECT sort_order FROM parts ORDER BY external_xid")]
        assert sort_orders == [0, 0]
    finally:
        conn.close()

def test_rvf_filename_component_collision_defense():
    """替换字符与超长名称都会追加原值短哈希，避免不同 xid 落盘撞名。"""
    from app.services.importer.sw_xml_importer import _safe_filename_component

    assert _safe_filename_component("xid-sg-005") == "xid-sg-005"
    replaced = _safe_filename_component("a/b")
    literal = _safe_filename_component("a_b")
    assert literal == "a_b"
    assert replaced != literal
    assert replaced.startswith("a_b_")
    assert _safe_filename_component("a b") != _safe_filename_component("a_b")
    long_name = "x" * 200
    truncated = _safe_filename_component(long_name)
    assert len(truncated) <= 80 and truncated.startswith("x" * 67)
    # 不同原始值即使清理后前缀相同也必须不同
    assert _safe_filename_component("x" * 200) != _safe_filename_component("x" * 199 + "y")
