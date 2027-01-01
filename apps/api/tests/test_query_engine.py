"""TASK-010 验收：多跳追溯与路径查询引擎（递归 CTE + 防环 + 截断）。"""
from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

API = "/api/v1"

from tests.test_meta_workspace_api import _assert_error, _import_sqlite


def _find_wid(client: TestClient, name: str) -> str:
    body = client.get(f"{API}/workspaces?limit=200").json()
    return next(item["id"] for item in body["items"] if item["name"] == name)


def _search(client: TestClient, wid: str, **params) -> dict:
    resp = client.get(f"{API}/workspaces/{wid}/items", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _xid(client: TestClient, wid: str, xid: str) -> dict:
    items = _search(client, wid, q=xid)["items"]
    assert len(items) == 1, f"expected exactly one item for {xid}, got {len(items)}"
    return items[0]


def _post(client: TestClient, path: str, **payload) -> dict:
    resp = client.post(f"{API}/query/{path}", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_trace_fixture_hara_to_ecu(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    hara = _xid(client, wid, "xid-hara-001")
    ecu = _xid(client, wid, "xid-ecu-001")

    out = _post(client, "trace", workspace_id=wid, start_item_id=hara["id"], direction="out", max_depth=12)
    type_by_id = {n["id"]: n["item_type_sid"] for n in out["nodes"]}
    assert type_by_id[hara["id"]] == "HARA"
    depths = [n["depth"] for n in out["nodes"]]
    assert depths == sorted(depths) and depths[0] == 0
    # HARA→SG→FSC→FSR→ECU 四跳应可达 ECU
    assert ecu["id"] in type_by_id
    ecu_depth = next(n["depth"] for n in out["nodes"] if n["id"] == ecu["id"])
    assert 1 <= ecu_depth <= 4
    # 节点类型分布符合夹具链路
    assert set(type_by_id.values()) <= {"HARA", "SG", "FSC", "FSR", "ECU"}
    assert len(out["edges"]) >= len(out["nodes"]) - 1
    # 边两端都在节点集合内
    node_ids = {n["id"] for n in out["nodes"]}
    for e in out["edges"]:
        assert e["owner_item_id"] in node_ids and e["def_item_id"] in node_ids
    assert out["truncated"] is False and out["warnings"] == []

    # in 方向从 ECU 上行应回到 HARA
    up = _post(client, "trace", workspace_id=wid, start_item_id=ecu["id"], direction="in", max_depth=12)
    assert hara["id"] in {n["id"] for n in up["nodes"]}

    # both 方向包含并集
    both = _post(client, "trace", workspace_id=wid, start_item_id=ecu["id"], direction="both", max_depth=12)
    both_ids = {n["id"] for n in both["nodes"]}
    assert hara["id"] in both_ids


def test_trace_edge_sid_filters(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    sg = _xid(client, wid, "xid-sg-001")

    # 白名单：只展开 SG→FSC 的边类型
    known_pts = client.get(f"{API}/workspaces/{wid}/meta/part-types").json()["items"]
    sg_out = next(pt for pt in known_pts if pt["sid"].startswith("PT_SG_"))
    fsc_in = next(pt for pt in known_pts if pt["sid"].startswith("PT_FSC_"))

    out = _post(
        client, "trace", workspace_id=wid, start_item_id=sg["id"], direction="out",
        edge_sids={"include": [sg_out["sid"]]}, max_depth=12,
    )
    assert {e["part_type_sid"] for e in out["edges"]} <= {sg_out["sid"]}
    assert len(out["nodes"]) >= 1

    # 黑名单：排除 SG 出边后只有起点自身
    out2 = _post(
        client, "trace", workspace_id=wid, start_item_id=sg["id"], direction="out",
        edge_sids={"exclude": [sg_out["sid"]]},
    )
    assert [n["id"] for n in out2["nodes"]] == [sg["id"]]

    # 白名单 ∩ 黑名单为空 → 只有起点
    out3 = _post(
        client, "trace", workspace_id=wid, start_item_id=sg["id"], direction="out",
        edge_sids={"include": [sg_out["sid"]], "exclude": [sg_out["sid"]]},
    )
    assert [n["id"] for n in out3["nodes"]] == [sg["id"]]

    # 未知 PartType → 400
    err = _assert_error(
        client.post(
            f"{API}/query/trace",
            json={"workspace_id": wid, "start_item_id": sg["id"], "edge_sids": {"include": ["NOPE"]}},
        ),
        400,
        "unknown_part_type_sid",
    )
    assert err["details"]["unknown"] == ["NOPE"]


def test_trace_cycle_on_synthetic_graph(migrated_client, synthetic_demo_dir):
    client, db_path = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = uuid.UUID(_find_wid(client, "SQLite Demo"))

    conn = sqlite3.connect(db_path)
    try:
        # 取 SG / FSC 的 PartType 与两个 SG item
        sg_pt = conn.execute(
            "SELECT sid FROM meta_part_types WHERE workspace_id=? AND sid LIKE 'PT_SG_%'", (wid.hex,),
        ).fetchone()[0]
        a, b = conn.execute(
            "SELECT id, external_xid FROM items WHERE workspace_id=? AND external_xid IN ('xid-sg-001','xid-sg-002') ORDER BY external_xid",
            (wid.hex,),
        ).fetchall()
        # 环路：A→B→A（同一条边类型）
        for owner, defx in ((a[0], b[0]), (b[0], a[0])):
            conn.execute(
                "INSERT INTO parts (id, workspace_id, external_xid, part_type_sid, owner_item_id, def_item_id, part_name, sort_order, attributes) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, 0, '{}')",
                (uuid.uuid4().hex, wid.hex, f"cycle-{owner[:8]}-{defx[:8]}", sg_pt, owner, defx),
            )
        # 星型图：从 A 挂 60 个 SG 类型子节点（借用现有类型，使图超过 max_nodes=10）
        new_ids = []
        for i in range(60):
            iid = uuid.uuid4().hex
            new_ids.append(iid)
            conn.execute(
                "INSERT INTO items (id, workspace_id, external_xid, lineage_id, item_type_sid, name, version_label, version_num, is_latest, status, is_frozen, attributes, desc_format) "
                "VALUES (?, ?, ?, ?, 'SG', ?, '1', 1, 1, 'Released', 0, '{}', 'none')",
                (iid, wid.hex, f"stress-{i}", iid, f"Stress {i}"),
            )
            conn.execute(
                "INSERT INTO parts (id, workspace_id, external_xid, part_type_sid, owner_item_id, def_item_id, part_name, sort_order, attributes) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, 0, '{}')",
                (uuid.uuid4().hex, wid.hex, f"stress-edge-{i}", sg_pt, a[0], iid),
            )
        conn.commit()
    finally:
        conn.close()

    aid = uuid.UUID(a[0])
    # 环路不死循环：max_depth=12 正常返回
    resp = client.post(
        f"{API}/query/trace",
        json={"workspace_id": str(wid), "start_item_id": str(aid), "direction": "both", "max_depth": 12, "max_nodes": 500},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    ids = [n["id"] for n in body["nodes"]]
    assert len(ids) == len(set(ids))  # 无重复节点

    # max_nodes 截断：星型 60 子节点 + 起点，limit 10 → truncated
    small = client.post(
        f"{API}/query/trace",
        json={"workspace_id": str(wid), "start_item_id": str(aid), "direction": "out", "max_depth": 6, "max_nodes": 10},
    )
    assert small.status_code == 200
    small_body = small.json()
    assert small_body["truncated"] is True
    assert len(small_body["nodes"]) == 10
    assert small_body["warnings"]
    assert all(n["item_type_sid"] == "SG" for n in small_body["nodes"])

    # path：环路下 BFS 仍能找到最近路径
    bid = uuid.UUID(b[0])
    path = client.post(
        f"{API}/query/path",
        json={"workspace_id": str(wid), "start_item_id": str(aid), "target_item_id": str(bid), "direction": "out", "max_depth": 6},
    )
    assert path.status_code == 200
    pbody = path.json()
    assert pbody["found"] is True
    assert [n["id"] for n in pbody["nodes"]] == [str(aid), str(bid)]
    assert len(pbody["edges"]) == 1

    # path：stress 节点（1 跳）
    target = uuid.UUID(new_ids[0])
    path2 = client.post(
        f"{API}/query/path",
        json={"workspace_id": str(wid), "start_item_id": str(aid), "target_item_id": str(target), "direction": "out"},
    )
    p2 = path2.json()
    assert p2["found"] is True and len(p2["nodes"]) == 2

    # path 不可达：in 方向只沿上游展开，下游 ECU 不会到达
    ecu1 = _search(client, str(wid), q="xid-ecu-001")["items"][0]
    unreachable = client.post(
        f"{API}/query/path",
        json={"workspace_id": str(wid), "start_item_id": str(aid), "target_item_id": ecu1["id"], "direction": "in"},
    )
    ub = unreachable.json()
    assert ub["found"] is False and ub["nodes"] == [] and ub["edges"] == []


def test_trace_and_path_validation(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")
    sg = _xid(client, wid, "xid-sg-001")

    # 非法方向（422 由 Pydantic 校验枚举拦截不了 str，这里走引擎 400）
    err = _assert_error(
        client.post(
            f"{API}/query/trace",
            json={"workspace_id": wid, "start_item_id": sg["id"], "direction": "diagonal"},
        ),
        400,
        "invalid_direction",
    )

    # max_depth / max_nodes 越界 → 422
    assert client.post(
        f"{API}/query/trace",
        json={"workspace_id": wid, "start_item_id": sg["id"], "max_depth": 13},
    ).status_code == 422
    assert client.post(
        f"{API}/query/trace",
        json={"workspace_id": wid, "start_item_id": sg["id"], "max_nodes": 0},
    ).status_code == 422

    # 起点 / 终点不存在 → 404
    ghost = str(uuid.uuid4())
    _assert_error(
        client.post(f"{API}/query/trace", json={"workspace_id": wid, "start_item_id": ghost}),
        404,
        "item_not_found",
    )
    _assert_error(
        client.post(
            f"{API}/query/path",
            json={"workspace_id": wid, "start_item_id": sg["id"], "target_item_id": ghost},
        ),
        404,
        "item_not_found",
    )

    # 起点即终点
    same = client.post(
        f"{API}/query/path",
        json={"workspace_id": wid, "start_item_id": sg["id"], "target_item_id": sg["id"]},
    )
    body = same.json()
    assert body["found"] is True and len(body["nodes"]) == 1 and body["edges"] == []
