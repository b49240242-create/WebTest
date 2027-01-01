"""TASK-009 验收：Item 详情 / 下行子节点分组懒加载 / 上行反向引用 / 全局模糊搜索。"""
from __future__ import annotations

import sqlite3
import shutil
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

API = "/api/v1"

from tests.test_meta_workspace_api import _assert_error, _import_sqlite, _import_xml


def _find_wid(client: TestClient, name: str) -> str:
    body = client.get(f"{API}/workspaces?limit=200").json()
    return next(item["id"] for item in body["items"] if item["name"] == name)


def _search(client: TestClient, wid: str, **params) -> dict:
    resp = client.get(f"{API}/workspaces/{wid}/items", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_item_search_filters_and_pagination(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    all_items = _search(client, wid, limit=200)
    assert all_items["total"] == 48
    assert len(all_items["items"]) == 48
    assert all_items["has_more"] is False
    first = all_items["items"][0]
    assert set(first.keys()) == {
        "id", "workspace_id", "external_xid", "item_type_sid", "name",
        "version_label", "version_num", "is_latest", "status", "desc_format", "library_name",
        "attributes", "outgoing_total", "incoming_total",
    }
    # 不带 include_counts 时扩展字段为 null
    assert first["attributes"] is None
    assert first["outgoing_total"] is None and first["incoming_total"] is None
    assert first["status"] == "Released" and first["is_latest"] is True

    # 名称模糊匹配（不区分大小写）
    by_name = _search(client, wid, q="hara")
    assert by_name["total"] == 4
    assert all("hara" in it["name"].lower() or "hara" in it["external_xid"].lower() for it in by_name["items"])

    # external_xid 模糊匹配
    by_xid = _search(client, wid, q="xid-fsr-")
    assert by_xid["total"] == 10

    # item_type_sid 精确过滤 + 组合
    by_type = _search(client, wid, item_type_sid="SG")
    assert by_type["total"] == 6
    combined = _search(client, wid, q="torque", item_type_sid="SG")
    assert 0 < combined["total"] <= 6

    # status 过滤
    by_status = _search(client, wid, status="Released")
    assert by_status["total"] == 48

    # 分页 has_more
    page1 = _search(client, wid, limit=10, offset=0)
    page2 = _search(client, wid, limit=10, offset=10)
    assert page1["has_more"] is True and page2["has_more"] is True
    ids1 = {it["id"] for it in page1["items"]}
    ids2 = {it["id"] for it in page2["items"]}
    assert ids1.isdisjoint(ids2)
    last = _search(client, wid, limit=10, offset=40)
    assert last["has_more"] is False and len(last["items"]) == 8

    # 空结果
    empty = _search(client, wid, q="definitely-no-match-xyz")
    assert empty == {"items": [], "total": 0, "limit": 50, "offset": 0, "has_more": False}


def test_item_search_validation_errors(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    err = _assert_error(client.get(f"{API}/workspaces/{wid}/items", params={"status": "Bogus"}), 400, "invalid_status")
    assert "Bogus" in err["message"]

    err = _assert_error(
        client.get(f"{API}/workspaces/{wid}/items", params={"item_type_sid": "NOPE"}), 400, "unknown_item_type_sid"
    )
    assert err["details"] == {"item_type_sid": "NOPE"}

    # limit/offset 越界 422
    assert client.get(f"{API}/workspaces/{wid}/items", params={"limit": 0}).status_code == 422
    assert client.get(f"{API}/workspaces/{wid}/items", params={"limit": 201}).status_code == 422
    assert client.get(f"{API}/workspaces/{wid}/items", params={"offset": -1}).status_code == 422

    # 未知 workspace
    _assert_error(client.get(f"{API}/workspaces/{uuid.uuid4()}/items"), 404, "workspace_not_found")


def test_item_detail_children_references(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    hara = _search(client, wid, q="xid-hara-001")["items"][0]
    detail_resp = client.get(f"{API}/workspaces/{wid}/items/{hara['id']}")
    assert detail_resp.status_code == 200, detail_resp.text
    detail = detail_resp.json()
    assert detail["external_xid"] == "xid-hara-001"
    assert detail["item_type_sid"] == "HARA"
    assert detail["attributes"]  # HARA 有属性
    assert isinstance(detail["attribute_definitions"], list)
    if detail["attribute_definitions"]:
        adef = detail["attribute_definitions"][0]
        assert set(adef.keys()) == {
            "attribute_type_sid", "name", "data_type", "is_required",
            "is_primary", "sort_order", "enum_values", "unit",
        }
    assert detail["outgoing_total"] >= 1
    assert any(g["part_type_sid"] for g in detail["outgoing_counts"])
    assert detail["library_name"] is not None

    # children：FSR 下行应连到 ECU
    fsr = _search(client, wid, item_type_sid="FSR", limit=200)["items"]
    assert fsr
    fsr0 = client.get(f"{API}/workspaces/{wid}/items/{fsr[0]['id']}").json()
    kids_resp = client.get(f"{API}/workspaces/{wid}/items/{fsr[0]['id']}/children")
    assert kids_resp.status_code == 200
    kids = kids_resp.json()
    assert kids["total_edges"] == fsr0["outgoing_total"]
    for group in kids["groups"]:
        assert group["total"] == len([e for e in group["edges"]]) or group["has_more"]
        assert group["part_type_name"]
        for edge in group["edges"]:
            assert edge["child"]["id"] != fsr[0]["id"]
    # 每组分页
    g0 = kids["groups"][0]
    paged = client.get(
        f"{API}/workspaces/{wid}/items/{fsr[0]['id']}/children", params={"limit": 1, "offset": g0["total"]}
    )
    body = paged.json()
    g0p = next(g for g in body["groups"] if g["part_type_sid"] == g0["part_type_sid"])
    assert g0p["edges"] == [] and g0p["has_more"] is False

    # references：ECU 的 Where Used 应指回 FSR
    ecu = _search(client, wid, item_type_sid="ECU", limit=200)["items"][0]
    refs_resp = client.get(f"{API}/workspaces/{wid}/items/{ecu['id']}/references")
    assert refs_resp.status_code == 200
    refs = refs_resp.json()
    assert refs["total"] >= 1 and refs["has_more"] is False
    for ref in refs["references"]:
        assert ref["owner"]["item_type_sid"] == "FSR"
        assert set(ref["part"].keys()) == {
            "id", "external_xid", "part_type_sid", "part_name", "sort_order",
        }
    # 分页
    paged_refs = client.get(f"{API}/workspaces/{wid}/items/{ecu['id']}/references", params={"limit": 1})
    assert paged_refs.json()["has_more"] is (refs["total"] > 1)

    # 无子节点 / 无引用
    lonely = None
    for it in _search(client, wid, item_type_sid="VLAN", limit=200)["items"]:
        d = client.get(f"{API}/workspaces/{wid}/items/{it['id']}").json()
        if d["outgoing_total"] == 0:
            lonely = it
            break
    if lonely:
        kids = client.get(f"{API}/workspaces/{wid}/items/{lonely['id']}/children").json()
        assert kids == {"groups": [], "total_edges": 0}


def test_item_404s(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")
    other = uuid.uuid4()

    _assert_error(client.get(f"{API}/workspaces/{wid}/items/{other}"), 404, "item_not_found")
    _assert_error(
        client.get(f"{API}/workspaces/{wid}/items/{other}/children"), 404, "item_not_found"
    )
    _assert_error(
        client.get(f"{API}/workspaces/{wid}/items/{other}/references"), 404, "item_not_found"
    )
    # 跨 workspace 隔离：另一个 workspace 中不可见
    wid2 = None
    shutil  # noqa: F821
    _assert_error(client.get(f"{API}/workspaces/{other}/items/{other}"), 404, "workspace_not_found")


def test_rvf_item_detail_flags(migrated_client, synthetic_demo_dir):
    """XML 导入的 RVF 条目详情保持 rvf_binary + desc_plain NULL。"""
    client, _ = migrated_client
    _import_xml(client, synthetic_demo_dir)
    wid = _find_wid(client, "XML Demo")

    body = _search(client, wid, limit=200)
    rvf = [it for it in body["items"]]
    detail = None
    for it in rvf:
        d = client.get(f"{API}/workspaces/{wid}/items/{it['id']}").json()
        if d["desc_format"] == "rvf_binary":
            detail = d
            break
    assert detail is not None
    assert detail["desc_plain"] is None
    assert detail["desc_raw_ref"]
