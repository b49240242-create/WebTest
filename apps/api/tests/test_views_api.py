"""TASK-015 验收：视图配置（Grid 列/筛选/排序）持久化 CRUD。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from tests.test_meta_workspace_api import _import_sqlite

API = "/api/v1"


def _find_wid(client: TestClient, name: str) -> str:
    body = client.get(f"{API}/workspaces?limit=200").json()
    return next(item["id"] for item in body["items"] if item["name"] == name)


def test_view_config_crud_roundtrip(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    config = {
        "columns": [
            {"kind": "field", "key": "external_xid"},
            {"kind": "attribute", "key": "AT_ASIL", "header": "ASIL"},
            {"kind": "count", "key": "outgoing_total"},
        ],
        "filters": {"item_type_sid": "SG", "status": None, "q": None},
        "sort": [{"key": "external_xid", "dir": "asc"}],
    }
    resp = client.post(
        f"{API}/workspaces/{wid}/views",
        json={"name": "安全目标矩阵", "view_type": "grid", "config": config, "is_shared": True},
    )
    assert resp.status_code == 200, resp.text
    created = resp.json()
    assert created["name"] == "安全目标矩阵"
    assert created["view_type"] == "grid"
    assert created["config"]["filters"]["item_type_sid"] == "SG"
    assert created["is_shared"] is True

    # 列表（全部 / 按 view_type 过滤）
    listed = client.get(f"{API}/workspaces/{wid}/views").json()
    assert listed["total"] == 1
    listed_grid = client.get(f"{API}/workspaces/{wid}/views", params={"view_type": "grid"}).json()
    assert listed_grid["total"] == 1
    listed_graph = client.get(f"{API}/workspaces/{wid}/views", params={"view_type": "graph"}).json()
    assert listed_graph["total"] == 0

    # 删除
    resp = client.delete(f"{API}/workspaces/{wid}/views/{created['id']}")
    assert resp.status_code == 204
    assert client.get(f"{API}/workspaces/{wid}/views").json()["total"] == 0


def test_view_config_validation(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    # 空名称
    resp = client.post(f"{API}/workspaces/{wid}/views", json={"name": "", "view_type": "grid"})
    assert resp.status_code == 422

    # 非法 view_type
    resp = client.post(f"{API}/workspaces/{wid}/views", json={"name": "x", "view_type": "dashboard"})
    assert resp.status_code == 422

    # 非法列表过滤参数
    resp = client.get(f"{API}/workspaces/{wid}/views", params={"view_type": "bogus"})
    assert resp.status_code == 400

    # 删除不存在的视图
    resp = client.delete(f"{API}/workspaces/{wid}/views/00000000000000000000000000000000")
    assert resp.status_code == 404
