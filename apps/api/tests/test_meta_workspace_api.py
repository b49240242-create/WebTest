"""TASK-008 验收：Workspace 管理、元模型字典/统计与角色映射 API。"""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

API = "/api/v1"


def _import_sqlite(client: TestClient, synthetic_demo_dir: Path, name: str = "SQLite Demo"):
    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    resp = client.post(
        f"{API}/workspaces/import/sqlite",
        files={"file": ("synthetic_demo.sqlite", src.read_bytes(), "application/octet-stream")},
        data={"workspace_name": name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _import_xml(client: TestClient, synthetic_demo_dir: Path, name: str = "XML Demo"):
    src = synthetic_demo_dir / "model_exchange_demo.xml"
    resp = client.post(
        f"{API}/workspaces/import/xml",
        files={"file": ("model_exchange_demo.xml", src.read_bytes(), "application/xml")},
        data={"workspace_name": name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _assert_error(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == code
    return body["error"]


def _unknown_uuid() -> str:
    return str(uuid.uuid4())


# --------------------------------------------------------------------------- #
# Workspace 列表 / 详情
# --------------------------------------------------------------------------- #


def test_list_and_detail_workspaces(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client

    empty = client.get(f"{API}/workspaces")
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}

    sqlite_body = _import_sqlite(client, synthetic_demo_dir, name="Demo SQLite")
    xml_body = _import_xml(client, synthetic_demo_dir, name="Demo XML")

    listing = client.get(f"{API}/workspaces")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 2
    assert body["limit"] == 50 and body["offset"] == 0
    by_name = {item["name"]: item for item in body["items"]}
    assert set(by_name) == {"Demo SQLite", "Demo XML"}

    sq = by_name["Demo SQLite"]
    assert sq["id"] == sqlite_body["workspace_id"]
    assert sq["source_type"] == "sqlite"
    assert sq["schema_version"] == "1"
    assert sq["created_at"]
    assert sq["counts"] == {
        "items": 48,
        "parts": 49,
        "libraries": 2,
        "item_types": 10,
        "part_types": 8,
        "attribute_types": 5,
        "role_mappings": 10,
        "import_jobs": 1,
    }
    xm = by_name["Demo XML"]
    assert xm["id"] == xml_body["workspace_id"]
    assert xm["source_type"] == "xml"
    assert xm["counts"]["items"] == 48
    assert xm["counts"]["parts"] == 49
    assert xm["counts"]["role_mappings"] == 0
    assert xm["counts"]["import_jobs"] == 1

    # 来源过滤 + 分页 + 参数校验
    only_xml = client.get(f"{API}/workspaces", params={"source_type": "xml"}).json()
    assert only_xml["total"] == 1
    assert [i["name"] for i in only_xml["items"]] == ["Demo XML"]

    page1 = client.get(f"{API}/workspaces", params={"limit": 1, "offset": 0}).json()
    page2 = client.get(f"{API}/workspaces", params={"limit": 1, "offset": 1}).json()
    assert page1["total"] == 2 and page2["total"] == 2
    assert len(page1["items"]) == 1 and len(page2["items"]) == 1
    assert page1["items"][0]["id"] != page2["items"][0]["id"]

    assert client.get(f"{API}/workspaces", params={"limit": 0}).status_code == 422
    assert client.get(f"{API}/workspaces", params={"limit": 201}).status_code == 422
    assert client.get(f"{API}/workspaces", params={"offset": -1}).status_code == 422
    assert client.get(f"{API}/workspaces", params={"source_type": "bogus"}).status_code == 422

    # 详情
    detail_resp = client.get(f"{API}/workspaces/{sqlite_body['workspace_id']}")
    assert detail_resp.status_code == 200, detail_resp.text
    detail = detail_resp.json()
    assert detail["id"] == sqlite_body["workspace_id"]
    assert detail["metadata_json"]["import"]["format"] == "sqlite"
    assert detail["metadata_json"]["import"]["filename"] == "synthetic_demo.sqlite"
    assert len(detail["items_by_type"]) == 10
    assert sum(t["count"] for t in detail["items_by_type"]) == 48
    assert detail["items_by_type"][0]["sid"] == "FSR"
    assert detail["items_by_type"][0]["name"] == "Functional Safety Requirement"
    assert detail["items_by_type"][0]["count"] == 10
    assert len(detail["parts_by_type"]) == 8
    assert sum(t["count"] for t in detail["parts_by_type"]) == 49
    assert detail["desc_format_counts"] == {"none": 0, "plain": 46, "html": 0, "rvf_binary": 2}

    xml_detail = client.get(f"{API}/workspaces/{xml_body['workspace_id']}").json()
    assert xml_detail["metadata_json"]["modelExchange"]["version"] == "1.0"
    assert xml_detail["desc_format_counts"]["rvf_binary"] == 2
    assert sum(t["count"] for t in xml_detail["items_by_type"]) == 48

    # 未知 workspace
    _assert_error(client.get(f"{API}/workspaces/{_unknown_uuid()}"), 404, "workspace_not_found")
    assert client.get(f"{API}/workspaces/not-a-uuid").status_code == 422

    # 幂等重复导入不新增 workspace
    again = client.post(
        f"{API}/workspaces/import/sqlite",
        files={
            "file": (
                "synthetic_demo.sqlite",
                (synthetic_demo_dir / "synthetic_demo.sqlite").read_bytes(),
                "application/octet-stream",
            )
        },
    )
    assert again.status_code == 200 and again.json()["idempotent"] is True
    assert client.get(f"{API}/workspaces").json()["total"] == 2


# --------------------------------------------------------------------------- #
# 元模型统计 / 类型字典
# --------------------------------------------------------------------------- #


def test_meta_summary_and_dictionary_sqlite_workspace(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    wid = _import_sqlite(client, synthetic_demo_dir)["workspace_id"]

    summary = client.get(f"{API}/workspaces/{wid}/meta/summary")
    assert summary.status_code == 200, summary.text
    s = summary.json()
    assert s["workspace_id"] == wid
    assert s["workspace_name"] == "SQLite Demo"
    assert s["source_type"] == "sqlite"
    assert s["meta_counts"] == {
        "obj_types": 10,
        "item_types": 10,
        "part_types": 8,
        "attribute_types": 5,
        "type_attributes": 8,
        "role_mappings": 10,
    }
    assert s["data_counts"] == {"libraries": 2, "items": 48, "parts": 49}
    assert s["desc_format_counts"] == {"none": 0, "plain": 46, "html": 0, "rvf_binary": 2}
    assert len(s["items_by_type"]) == 10 and sum(t["count"] for t in s["items_by_type"]) == 48
    assert len(s["parts_by_type"]) == 8 and sum(t["count"] for t in s["parts_by_type"]) == 49
    assert {t["sid"]: t["count"] for t in s["parts_by_type"]}["PT_FSR_ECU"] == 10

    # ItemType：含绑定属性与枚举值
    it_resp = client.get(f"{API}/workspaces/{wid}/meta/item-types")
    assert it_resp.status_code == 200
    it_body = it_resp.json()
    assert it_body["total"] == 10
    item_types = {t["sid"]: t for t in it_body["items"]}
    assert set(item_types) == {
        "CTRL",
        "ECU",
        "EP",
        "FSC",
        "FSR",
        "HARA",
        "IFC",
        "SG",
        "SVC",
        "VLAN",
    }
    sg = item_types["SG"]
    assert sg["name"] == "Safety Goal" and sg["parent_sid"] is None and sg["abstract"] is False
    assert len(sg["attributes"]) == 1
    asil = sg["attributes"][0]
    assert asil["sid"] == "AT_ASIL"
    assert asil["name"] == "ASIL Rating"
    assert asil["data_type"] == "enum"
    assert asil["is_required"] is True and asil["is_primary"] is True and asil["sort_order"] == 0
    assert asil["enum_values"] == ["QM", "A", "B", "C", "D"]
    assert asil["default_value"] == "QM"
    assert asil["is_multivalue"] is False

    fsr = item_types["FSR"]
    assert [a["sid"] for a in fsr["attributes"]] == ["AT_ASIL", "AT_SAFE_STATE"]
    assert fsr["attributes"][1]["sort_order"] == 1
    assert fsr["attributes"][1]["is_required"] is False
    assert fsr["attributes"][1]["data_type"] == "string"
    assert fsr["attributes"][1]["enum_values"] is None

    # PartType：含 owner/def 名称与绑定属性
    pt_resp = client.get(f"{API}/workspaces/{wid}/meta/part-types")
    assert pt_resp.status_code == 200
    pt_body = pt_resp.json()
    assert pt_body["total"] == 8
    part_types = {t["sid"]: t for t in pt_body["items"]}
    derives = part_types["PT_HARA_SG"]
    assert derives["name"] == "derivesSafetyGoal"
    assert derives["owner_item_type_sid"] == "HARA"
    assert derives["owner_item_type_name"] == "Hazardous Event"
    assert derives["def_obj_type_sid"] == "SG"
    assert derives["def_obj_type_name"] == "Safety Goal"
    assert derives["multiplicity"] == "1..*"
    assert derives["is_reference"] is False
    assert derives["attributes"] == []
    alloc = part_types["PT_FSR_ECU"]
    assert len(alloc["attributes"]) == 1
    assert alloc["attributes"][0]["sid"] == "AT_ASIL"
    assert alloc["attributes"][0]["is_required"] is False
    assert alloc["attributes"][0]["enum_values"] == ["QM", "A", "B", "C", "D"]

    # AttributeType：含枚举值与反向绑定
    at_resp = client.get(f"{API}/workspaces/{wid}/meta/attribute-types")
    assert at_resp.status_code == 200
    at_body = at_resp.json()
    assert at_body["total"] == 5
    attribute_types = {t["sid"]: t for t in at_body["items"]}
    at_asil = attribute_types["AT_ASIL"]
    assert at_asil["data_type"] == "enum"
    assert at_asil["enum_values"] == ["QM", "A", "B", "C", "D"]
    assert at_asil["default_value"] == "QM"
    assert at_asil["unit"] is None
    bound_refs = {(b["bind_type"], b["owner_type_sid"]) for b in at_asil["bound_to"]}
    assert bound_refs == {
        ("item", "SG"),
        ("item", "FSC"),
        ("item", "FSR"),
        ("part", "PT_FSR_ECU"),
    }
    vlan_id = attribute_types["AT_VLAN_ID"]
    assert vlan_id["data_type"] == "int"
    assert vlan_id["enum_values"] is None
    assert vlan_id["bound_to"] == [{"bind_type": "item", "owner_type_sid": "VLAN"}]

    # ObjType
    obj_body = client.get(f"{API}/workspaces/{wid}/meta/obj-types").json()
    assert obj_body["total"] == 10
    objs = {o["sid"]: o for o in obj_body["items"]}
    assert objs["SG"]["name"] == "Safety Goal"

    # 枚举
    enums_resp = client.get(f"{API}/workspaces/{wid}/meta/enums")
    assert enums_resp.status_code == 200
    enums = enums_resp.json()
    assert enums["version_status"] == ["InWork", "InReview", "Released", "Deprecated"]
    assert enums["desc_format"] == ["none", "plain", "html", "rvf_binary"]
    assert "enum" in enums["attribute_data_type"]
    assert enums["binding_kind"] == ["item", "part"]
    assert enums["source_type"] == ["sqlite", "xml", "native"]
    assert client.get(f"{API}/meta/enums").json() == enums

    # 未知 workspace 的统一 404
    for path in (
        "summary",
        "dictionary",
        "item-types",
        "part-types",
        "attribute-types",
        "obj-types",
        "enums",
        "role-mappings",
    ):
        _assert_error(
            client.get(f"{API}/workspaces/{_unknown_uuid()}/meta/{path}"),
            404,
            "workspace_not_found",
        )


def test_meta_dictionary_matches_individual_endpoints_and_xml_workspace(
    migrated_client, synthetic_demo_dir
):
    client, _ = migrated_client
    sqlite_wid = _import_sqlite(client, synthetic_demo_dir)["workspace_id"]

    dictionary = client.get(f"{API}/workspaces/{sqlite_wid}/meta/dictionary")
    assert dictionary.status_code == 200, dictionary.text
    d = dictionary.json()
    assert d["workspace_id"] == sqlite_wid
    assert d["item_types"] == client.get(f"{API}/workspaces/{sqlite_wid}/meta/item-types").json()["items"]
    assert d["part_types"] == client.get(f"{API}/workspaces/{sqlite_wid}/meta/part-types").json()["items"]
    assert (
        d["attribute_types"]
        == client.get(f"{API}/workspaces/{sqlite_wid}/meta/attribute-types").json()["items"]
    )
    assert d["obj_types"] == client.get(f"{API}/workspaces/{sqlite_wid}/meta/obj-types").json()["items"]
    assert (
        d["role_mappings"]
        == client.get(f"{API}/workspaces/{sqlite_wid}/meta/role-mappings").json()
    )
    assert d["enums"] == client.get(f"{API}/meta/enums").json()
    assert len(d["role_mappings"]["roles"]) == 10

    # XML 导入的 workspace：无 TypeAttributes / 无 RoleMapping，但字典仍可完整枚举
    xml_wid = _import_xml(client, synthetic_demo_dir)["workspace_id"]
    xs = client.get(f"{API}/workspaces/{xml_wid}/meta/summary").json()
    assert xs["meta_counts"] == {
        "obj_types": 10,
        "item_types": 10,
        "part_types": 8,
        "attribute_types": 5,
        "type_attributes": 0,
        "role_mappings": 0,
    }
    assert xs["data_counts"] == {"libraries": 2, "items": 48, "parts": 49}
    assert xs["desc_format_counts"] == {"none": 0, "plain": 46, "html": 0, "rvf_binary": 2}

    xd = client.get(f"{API}/workspaces/{xml_wid}/meta/dictionary").json()
    assert len(xd["item_types"]) == 10 and len(xd["part_types"]) == 8
    assert len(xd["attribute_types"]) == 5 and len(xd["obj_types"]) == 10
    assert xd["role_mappings"]["roles"] == [] and xd["role_mappings"]["warnings"] == []
    x_sg = next(t for t in xd["item_types"] if t["sid"] == "SG")
    assert x_sg["attributes"] == []
    x_asil = next(a for a in xd["attribute_types"] if a["sid"] == "AT_ASIL")
    assert x_asil["enum_values"] == ["QM", "A", "B", "C", "D"]
    assert x_asil["default_value"] == "QM"
    assert x_asil["bound_to"] == []


# --------------------------------------------------------------------------- #
# 角色映射：读取 / PUT / JSON 上传
# --------------------------------------------------------------------------- #


def test_role_mappings_get_put_and_validation(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    wid = _import_sqlite(client, synthetic_demo_dir)["workspace_id"]
    url = f"{API}/workspaces/{wid}/meta/role-mappings"

    initial = client.get(url)
    assert initial.status_code == 200, initial.text
    profile = initial.json()
    assert profile["workspace_id"] == wid
    assert profile["profile"] is None and profile["description"] is None
    assert profile["warnings"] == []
    assert len(profile["roles"]) == 10
    assert [r["logical_role"] for r in profile["roles"]] == sorted(
        r["logical_role"] for r in profile["roles"]
    )
    sg_role = next(r for r in profile["roles"] if r["logical_role"] == "SafetyGoal")
    assert sg_role["target_sid"] == "SG"
    assert sg_role["description"] == "Safety goal item type."
    assert sg_role["target_exists"] is True
    assert sg_role["target_kind"] == "item_type"
    assert sg_role["target_name"] == "Safety Goal"
    assert all(r["target_exists"] for r in profile["roles"])

    # 合法替换：item_type + part_type 各一条
    new_payload = {
        "profile": "custom_profile",
        "description": "Custom role mapping",
        "roles": [
            {"logical_role": "SafetyGoal", "target_sid": "SG", "description": "safety goal"},
            {"logical_role": "TraceEdge", "target_sid": "PT_HARA_SG"},
        ],
    }
    updated = client.put(url, json=new_payload)
    assert updated.status_code == 200, updated.text
    after = updated.json()
    assert after["profile"] == "custom_profile"
    assert after["description"] == "Custom role mapping"
    assert after["warnings"] == []
    assert len(after["roles"]) == 2
    assert [r["logical_role"] for r in after["roles"]] == ["SafetyGoal", "TraceEdge"]
    edge_role = next(r for r in after["roles"] if r["logical_role"] == "TraceEdge")
    assert edge_role["target_sid"] == "PT_HARA_SG"
    assert edge_role["target_exists"] is True
    assert edge_role["target_kind"] == "part_type"
    assert edge_role["target_name"] == "derivesSafetyGoal"

    # 持久化：GET 一致、summary 计数同步、详情元数据保留
    refetched = client.get(url).json()
    assert refetched == after
    assert client.get(f"{API}/workspaces/{wid}/meta/summary").json()["meta_counts"]["role_mappings"] == 2
    detail = client.get(f"{API}/workspaces/{wid}").json()
    assert detail["counts"]["role_mappings"] == 2
    assert detail["metadata_json"]["roleMappingProfile"]["profile"] == "custom_profile"
    assert detail["metadata_json"]["import"]["format"] == "sqlite"  # 原有导入元数据未被覆盖

    # 校验失败：重复 logical_role
    err = _assert_error(
        client.put(
            url,
            json={
                "roles": [
                    {"logical_role": "Dup", "target_sid": "SG"},
                    {"logical_role": "Dup", "target_sid": "HARA"},
                ]
            },
        ),
        400,
        "duplicate_logical_role",
    )
    assert err["details"] == {"logical_roles": ["Dup"]}

    # 校验失败：未知 target_sid
    err = _assert_error(
        client.put(
            url,
            json={
                "roles": [
                    {"logical_role": "Ok", "target_sid": "SG"},
                    {"logical_role": "Bad", "target_sid": "NO_SUCH_SID"},
                ]
            },
        ),
        400,
        "unknown_target_sid",
    )
    assert err["details"]["unknown"] == [{"logical_role": "Bad", "target_sid": "NO_SUCH_SID"}]

    # 请求体校验失败：空白 logical_role / 未知字段 / roles 非数组
    _assert_error(
        client.put(url, json={"roles": [{"logical_role": "   ", "target_sid": "SG"}]}),
        422,
        "validation_error",
    )
    _assert_error(
        client.put(url, json={"roles": [{"logical_role": "A", "target_sid": "SG", "x": 1}]}),
        422,
        "validation_error",
    )
    _assert_error(client.put(url, json={"roles": "nope"}), 422, "validation_error")
    _assert_error(client.put(url, json={"roles": [], "unknown_key": 1}), 422, "validation_error")

    # 失败的 PUT 不改变既有数据
    still = client.get(url).json()
    assert still == after

    # 清空全部映射
    cleared = client.put(url, json={"roles": []})
    assert cleared.status_code == 200
    assert cleared.json()["roles"] == []
    assert cleared.json()["profile"] is None
    assert client.get(f"{API}/workspaces/{wid}/meta/summary").json()["meta_counts"]["role_mappings"] == 0

    # 未知 workspace
    _assert_error(
        client.put(f"{API}/workspaces/{_unknown_uuid()}/meta/role-mappings", json={"roles": []}),
        404,
        "workspace_not_found",
    )


def test_role_mappings_import_json_upload(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    wid = _import_sqlite(client, synthetic_demo_dir)["workspace_id"]
    url = f"{API}/workspaces/{wid}/meta/role-mappings/import"
    roles_json_path = synthetic_demo_dir / "roles.json"
    roles_payload = json.loads(roles_json_path.read_text(encoding="utf-8"))

    resp = client.post(
        url,
        files={"file": ("roles.json", roles_json_path.read_bytes(), "application/json")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["profile"] == roles_payload["profile"]
    assert body["description"] == roles_payload["description"]
    assert body["warnings"] == []
    assert len(body["roles"]) == 10
    assert all(r["target_exists"] for r in body["roles"])
    assert body == client.get(f"{API}/workspaces/{wid}/meta/role-mappings").json()

    # UTF-8 BOM 也可解析
    bom = b"\xef\xbb\xbf" + json.dumps(
        {"profile": "bom", "roles": [{"logical_role": "SafetyGoal", "target_sid": "SG"}]}
    ).encode("utf-8")
    bom_resp = client.post(url, files={"file": ("roles.json", bom, "application/json")})
    assert bom_resp.status_code == 200, bom_resp.text
    assert bom_resp.json()["profile"] == "bom"
    assert [r["logical_role"] for r in bom_resp.json()["roles"]] == ["SafetyGoal"]

    # 非法扩展名
    _assert_error(
        client.post(url, files={"file": ("roles.txt", roles_json_path.read_bytes(), "text/plain")}),
        400,
        "invalid_file_extension",
    )
    # 空文件
    _assert_error(
        client.post(url, files={"file": ("roles.json", b"   ", "application/json")}),
        400,
        "invalid_role_mapping_json",
    )
    # 非 UTF-8
    _assert_error(
        client.post(url, files={"file": ("roles.json", b"\xff\xfe\x00", "application/json")}),
        400,
        "invalid_role_mapping_json",
    )
    # 非法 JSON
    _assert_error(
        client.post(url, files={"file": ("roles.json", b"{not json", "application/json")}),
        400,
        "invalid_role_mapping_json",
    )
    # 根节点非对象
    _assert_error(
        client.post(url, files={"file": ("roles.json", b"[]", "application/json")}),
        400,
        "invalid_role_mapping_json",
    )
    # 字段校验失败（缺少 roles）
    err = _assert_error(
        client.post(url, files={"file": ("roles.json", b'{"profile":"x"}', "application/json")}),
        400,
        "invalid_role_mapping_payload",
    )
    assert "details" in err
    # 字段校验失败（空白 logical_role）
    _assert_error(
        client.post(
            url,
            files={
                "file": (
                    "roles.json",
                    b'{"roles":[{"logical_role":"  ","target_sid":"SG"}]}',
                    "application/json",
                )
            },
        ),
        400,
        "invalid_role_mapping_payload",
    )
    # 业务校验：未知 target_sid
    err = _assert_error(
        client.post(
            url,
            files={
                "file": (
                    "roles.json",
                    b'{"roles":[{"logical_role":"X","target_sid":"MISSING"}]}',
                    "application/json",
                )
            },
        ),
        400,
        "unknown_target_sid",
    )
    assert err["details"]["unknown"] == [{"logical_role": "X", "target_sid": "MISSING"}]
    # 超过 2MB
    oversized = b'{"roles":[]}' + b" " * (2 * 1024 * 1024 + 1)
    _assert_error(
        client.post(url, files={"file": ("roles.json", oversized, "application/json")}),
        413,
        "payload_too_large",
    )
    # 失败的请求未破坏原映射
    assert len(client.get(f"{API}/workspaces/{wid}/meta/role-mappings").json()["roles"]) == 1

    # 未知 workspace
    _assert_error(
        client.post(
            f"{API}/workspaces/{_unknown_uuid()}/meta/role-mappings/import",
            files={"file": ("roles.json", roles_json_path.read_bytes(), "application/json")},
        ),
        404,
        "workspace_not_found",
    )


# --------------------------------------------------------------------------- #
# Workspace 删除
# --------------------------------------------------------------------------- #


def _seed_governance_rows(db_path: Path, workspace_id: str, item_id: str, library_id: str) -> None:
    """直接向 SQLite 写入各类治理 / 权限行，验证删除时会被一并清理。"""
    conn = sqlite3.connect(db_path)
    now = "2026-01-01 00:00:00.000000"
    user_id = uuid.uuid4().hex
    group_id = uuid.uuid4().hex
    issue_id = uuid.uuid4().hex
    run_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO users (id, username, display_name, email, password_hash, is_active, is_admin, "
        "created_at, updated_at) VALUES (?, 'tester', 'Tester', NULL, NULL, 1, 0, ?, ?)",
        (user_id, now, now),
    )
    conn.execute(
        "INSERT INTO groups (id, workspace_id, name, description, created_at) VALUES (?, ?, 'ws-group', NULL, ?)",
        (group_id, workspace_id, now),
    )
    conn.execute("INSERT INTO group_members (group_id, user_id) VALUES (?, ?)", (group_id, user_id))
    conn.execute(
        "INSERT INTO library_acls (id, library_id, principal_type, principal_id, permission, created_at) "
        "VALUES (?, ?, 'user', ?, 'read', ?)",
        (uuid.uuid4().hex, library_id, user_id, now),
    )
    conn.execute(
        "INSERT INTO issues (id, workspace_id, title, description, status, assignee_user_id, created_by, "
        "created_at, updated_at) VALUES (?, ?, 'issue 1', NULL, 'New', NULL, NULL, ?, ?)",
        (issue_id, workspace_id, now, now),
    )
    conn.execute(
        "INSERT INTO issue_refs (id, issue_id, item_id, part_id, created_at) VALUES (?, ?, ?, NULL, ?)",
        (uuid.uuid4().hex, issue_id, item_id, now),
    )
    conn.execute(
        "INSERT INTO view_configs (id, workspace_id, name, view_type, config, is_shared, created_by, "
        "created_at, updated_at) VALUES (?, ?, 'grid-1', 'grid', '{}', 0, NULL, ?, ?)",
        (uuid.uuid4().hex, workspace_id, now, now),
    )
    conn.execute(
        "INSERT INTO consistency_runs (id, workspace_id, rule_pack_version, status, summary_json, "
        "triggered_by, started_at, finished_at, created_at) VALUES (?, ?, 'v1', 'pending', NULL, NULL, NULL, NULL, ?)",
        (run_id, workspace_id, now),
    )
    conn.execute(
        "INSERT INTO consistency_findings (id, run_id, rule_id, severity, target_type, target_id, "
        "target_external_xid, message, suggestion, details, created_at) "
        "VALUES (?, ?, 'R001', 'error', 'item', ?, 'xid', 'finding', NULL, NULL, ?)",
        (uuid.uuid4().hex, run_id, item_id, now),
    )
    conn.execute(
        "INSERT INTO audit_logs (id, workspace_id, actor_user_id, action, object_type, object_id, "
        "object_external_xid, before_json, after_json, reason, created_at) "
        "VALUES (?, ?, NULL, 'update', 'item', NULL, 'xid', NULL, NULL, NULL, ?)",
        (uuid.uuid4().hex, workspace_id, now),
    )
    conn.commit()
    conn.close()


def test_delete_workspace_cleans_target_rows_rvf_and_governance(migrated_client, synthetic_demo_dir, tmp_path):
    client, db_path = migrated_client
    # migrated_client 的 DATA_DIR 为 tmp_path/"data"
    sqlite_wid = _import_sqlite(client, synthetic_demo_dir, name="To Delete")["workspace_id"]
    xml_wid = _import_xml(client, synthetic_demo_dir, name="Keep Me")["workspace_id"]

    # 全局失败任务（workspace_id IS NULL）删除时不应受影响
    conn = sqlite3.connect(db_path)
    global_job_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO import_jobs (id, workspace_id, source_type, filename, status, progress, "
        "stats_json, warnings_json, error_message, started_at, finished_at, created_at) "
        "VALUES (?, NULL, 'sqlite', 'bad.sqlite', 'failed', 0, NULL, NULL, 'boom', NULL, NULL, "
        "'2026-01-01 00:00:00.000000')",
        (global_job_id,),
    )
    conn.commit()
    sqlite_hex = uuid.UUID(sqlite_wid).hex
    item_id, library_id = conn.execute(
        "SELECT id, (SELECT id FROM libraries WHERE workspace_id = ? LIMIT 1) FROM items "
        "WHERE workspace_id = ? LIMIT 1",
        (sqlite_hex, sqlite_hex),
    ).fetchone()
    conn.close()

    _seed_governance_rows(db_path, sqlite_hex, item_id, library_id)

    # 为待删除 workspace 构造一个 RVF 落盘文件（XML workspace 已有导入生成的 2 个）
    sqlite_rvf = tmp_path / "data" / "rvf" / sqlite_wid
    sqlite_rvf.mkdir(parents=True, exist_ok=True)
    (sqlite_rvf / "fake.rvf.b64").write_bytes(b"U1lOVEgtUlZG")
    xml_rvf = tmp_path / "data" / "rvf" / xml_wid
    assert len(list(xml_rvf.glob("*.rvf.b64"))) == 2

    resp = client.delete(f"{API}/workspaces/{sqlite_wid}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["workspace_id"] == sqlite_wid
    assert body["deleted"] is True
    assert body["rvf_files_removed"] == 1
    assert body["deleted_rows"] == {
        "consistency_findings": 1,
        "consistency_runs": 1,
        "issue_refs": 1,
        "issues": 1,
        "view_configs": 1,
        "audit_logs": 1,
        "library_acls": 1,
        "group_members": 1,
        "groups": 1,
        "import_jobs": 1,
        "parts": 49,
        "items": 48,
        "libraries": 2,
        "role_mappings": 10,
        "meta_type_attributes": 8,
        "meta_part_types": 8,
        "meta_item_types": 10,
        "meta_attribute_types": 5,
        "meta_obj_types": 10,
        "workspaces": 1,
    }
    assert not sqlite_rvf.exists()
    assert client.get(f"{API}/workspaces/{sqlite_wid}").status_code == 404
    _assert_error(client.delete(f"{API}/workspaces/{sqlite_wid}"), 404, "workspace_not_found")

    # 另一 workspace 完好无损
    listing = client.get(f"{API}/workspaces").json()
    assert listing["total"] == 1
    assert listing["items"][0]["id"] == xml_wid
    assert listing["items"][0]["counts"]["items"] == 48
    assert len(list(xml_rvf.glob("*.rvf.b64"))) == 2
    xd = client.get(f"{API}/workspaces/{xml_wid}").json()
    assert xd["counts"]["parts"] == 49
    assert xd["counts"]["import_jobs"] == 1

    # 被删 workspace 的行确实清空；全局失败任务与 XML workspace 的行保留
    conn = sqlite3.connect(db_path)
    try:
        per_table = {
            "items": "workspace_id",
            "parts": "workspace_id",
            "libraries": "workspace_id",
            "role_mappings": "workspace_id",
            "meta_obj_types": "workspace_id",
            "meta_item_types": "workspace_id",
            "meta_part_types": "workspace_id",
            "meta_attribute_types": "workspace_id",
            "meta_type_attributes": "workspace_id",
            "import_jobs": "workspace_id",
            "issues": "workspace_id",
            "view_configs": "workspace_id",
            "consistency_runs": "workspace_id",
            "audit_logs": "workspace_id",
            "groups": "workspace_id",
            "workspaces": "id",
        }
        for table, column in per_table.items():
            remaining = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (sqlite_hex,)
            ).fetchone()[0]
            assert remaining == 0, f"{table} still has rows for deleted workspace"
        for table in ("consistency_findings", "issue_refs", "group_members", "library_acls"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
        # 用户为全局实体，不受 workspace 级联删除影响（TASK-018 起还有首次登录引导创建的 admin）
        assert conn.execute("SELECT COUNT(*) FROM users WHERE username = 'tester'").fetchone()[0] == 1
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM import_jobs WHERE id = ? AND workspace_id IS NULL",
                (global_job_id,),
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM items WHERE workspace_id = ?", (uuid.UUID(xml_wid).hex,)
            ).fetchone()[0]
            == 48
        )
    finally:
        conn.close()

    # 删除 XML workspace：RVF 目录一并清理（2 个文件）
    resp2 = client.delete(f"{API}/workspaces/{xml_wid}")
    assert resp2.status_code == 200, resp2.text
    body2 = resp2.json()
    assert body2["rvf_files_removed"] == 2
    assert body2["deleted_rows"]["meta_type_attributes"] == 0
    assert body2["deleted_rows"]["role_mappings"] == 0
    assert body2["deleted_rows"]["items"] == 48
    assert body2["deleted_rows"]["parts"] == 49
    assert body2["deleted_rows"]["workspaces"] == 1
    assert not xml_rvf.exists()
    assert client.get(f"{API}/workspaces").json()["total"] == 0
    # 全局失败 import job 依然保留
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM import_jobs").fetchone()[0] == 1
    finally:
        conn.close()
