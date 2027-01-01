"""TASK-011 验收：一致性检查引擎与预置规则包。

基线：干净夹具 0 findings；用 sqlite3 直接改目标库注入缺陷后逐规则检出。
"""
from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

API = "/api/v1"

from tests.test_meta_workspace_api import _assert_error, _import_sqlite


def _find_wid(client: TestClient, name: str = "SQLite Demo") -> str:
    body = client.get(f"{API}/workspaces?limit=200").json()
    return next(item["id"] for item in body["items"] if item["name"] == name)


def _run(client: TestClient, wid: str, **payload) -> dict:
    resp = client.post(f"{API}/workspaces/{wid}/checks/run", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _findings(client: TestClient, wid: str, run_id: str) -> list[dict]:
    detail = client.get(f"{API}/workspaces/{wid}/checks/runs/{run_id}?findings_limit=1000")
    assert detail.status_code == 200, detail.text
    return detail.json()["findings"]


def _rules_by_id(client: TestClient, wid: str) -> dict[str, dict]:
    body = client.get(f"{API}/workspaces/{wid}/checks/rules").json()
    assert body["rule_pack_version"] == "preset-1"
    return {r["rule_id"]: r for r in body["rules"]}


CHAIN_CONFIG = {
    "trace_chain_broken": {
        "chains": [
            {"name": "safety", "steps": ["HARA", "SG", "FSC", "FSR", "ECU"]},
            {"name": "soa", "steps": ["SVC", "IFC", "EP", "VLAN", "CTRL"]},
        ]
    },
    "topology_unbound": {
        "must_connect": [{"item_type_sid": "EP", "part_type_sid": "PT_EP_VLAN", "direction": "out"}]
    },
}


def test_rule_pack_and_clean_baseline(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client)

    rules = _rules_by_id(client, wid)
    assert set(rules) == {
        "dangling_edge", "edge_type_mismatch", "required_attribute_missing",
        "enum_value_invalid", "trace_chain_broken", "topology_unbound",
    }
    assert all(r["severity"] == "error" for r in rules.values())

    result = _run(client, wid, rule_config=CHAIN_CONFIG)
    assert result["status"] == "succeeded"
    assert result["finding_count"] == 0
    assert result["summary_json"]["total_findings"] == 0

    runs = client.get(f"{API}/workspaces/{wid}/checks/runs").json()
    assert runs["total"] == 1 and runs["runs"][0]["id"] == result["id"]


def test_detect_injected_defects(migrated_client, synthetic_demo_dir):
    """注入四类缺陷：悬空边、类型不匹配、必填属性缺失、枚举非法。"""
    client, db_path = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = uuid.UUID(_find_wid(client))

    conn = sqlite3.connect(db_path)
    try:
        hex_wid = wid.hex
        fsr_pt = conn.execute("SELECT sid FROM meta_part_types WHERE sid='PT_FSR_ECU'").fetchone()[0]
        sg_item = conn.execute(
            "SELECT id FROM items WHERE workspace_id=? AND external_xid='xid-sg-001'", (hex_wid,)
        ).fetchone()[0]
        # 1) 悬空边：owner SG → def NULL
        conn.execute(
            "INSERT INTO parts (id, workspace_id, external_xid, part_type_sid, owner_item_id, def_item_id, sort_order, attributes) "
            "VALUES (?, ?, 'dangling-1', ?, ?, NULL, 0, '{}')",
            (uuid.uuid4().hex, hex_wid, fsr_pt, sg_item),
        )
        # 2) 类型不匹配：HARA 作为 owner 挂 PT_FSR_ECU（声明 owner FSR）
        hara_item = conn.execute(
            "SELECT id FROM items WHERE workspace_id=? AND external_xid='xid-hara-001'", (hex_wid,)
        ).fetchone()[0]
        ecu_item = conn.execute(
            "SELECT id FROM items WHERE workspace_id=? AND external_xid='xid-ecu-001'", (hex_wid,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO parts (id, workspace_id, external_xid, part_type_sid, owner_item_id, def_item_id, sort_order, attributes) "
            "VALUES (?, ?, 'mismatch-1', ?, ?, ?, 0, '{}')",
            (uuid.uuid4().hex, hex_wid, fsr_pt, hara_item, ecu_item),
        )
        # 3) 必填属性缺失：SG 的 AT_ASIL 置空（删除 key）
        conn.execute(
            "UPDATE items SET attributes='{}' WHERE workspace_id=? AND external_xid='xid-sg-002'", (hex_wid,)
        )
        # 4) 枚举非法：SG 的 AT_ASIL 改成 'ZZ'
        conn.execute(
            "UPDATE items SET attributes=json_set(attributes, '$.AT_ASIL', 'ZZ') "
            "WHERE workspace_id=? AND external_xid='xid-sg-003'", (hex_wid,),
        )
        conn.commit()
    finally:
        conn.close()

    result = _run(client, str(wid), rule_config=CHAIN_CONFIG)
    assert result["status"] == "succeeded"
    findings = _findings(client, str(wid), result["id"])

    by_rule: dict[str, list[dict]] = {}
    for f in findings:
        by_rule.setdefault(f["rule_id"], []).append(f)

    assert {f["target_external_xid"] for f in by_rule.get("dangling_edge", [])} == {"dangling-1"}
    mismatch_xids = {f["target_external_xid"] for f in by_rule.get("edge_type_mismatch", [])}
    assert "mismatch-1" in mismatch_xids
    missing_xids = {f["target_external_xid"] for f in by_rule.get("required_attribute_missing", [])}
    assert "xid-sg-002" in missing_xids
    enum_xids = {f["target_external_xid"] for f in by_rule.get("enum_value_invalid", [])}
    assert "xid-sg-003" in enum_xids
    enum_f = next(f for f in by_rule["enum_value_invalid"] if f["target_external_xid"] == "xid-sg-003")
    assert "ZZ" in enum_f["message"]

    assert result["summary_json"]["severity_counts"] == {"error": result["finding_count"]}
    # 每条 finding 有建议与 details
    assert all(f["suggestion"] for f in findings)
    assert all(f["details"] is not None for f in findings)


def test_detect_broken_trace_chain_and_unbound_topology(migrated_client, synthetic_demo_dir):
    """故意断开的 FSR 链路与未绑定 VLAN 的 Endpoint（验收标准场景）。"""
    client, db_path = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = uuid.UUID(_find_wid(client))
    hex_wid = wid.hex

    conn = sqlite3.connect(db_path)
    try:
        # 断链：删除 xid-fsr-001 的所有出边（FSR→ECU），使其成为断链 FSR
        fsr1 = conn.execute(
            "SELECT id FROM items WHERE workspace_id=? AND external_xid='xid-fsr-001'", (hex_wid,)
        ).fetchone()[0]
        conn.execute("DELETE FROM parts WHERE workspace_id=? AND owner_item_id=?", (hex_wid, fsr1))
        # 拓扑未绑定：删除 xid-ep-002 的 EP→VLAN 边
        ep2 = conn.execute(
            "SELECT id FROM items WHERE workspace_id=? AND external_xid='xid-ep-002'", (hex_wid,)
        ).fetchone()[0]
        conn.execute("DELETE FROM parts WHERE workspace_id=? AND owner_item_id=?", (hex_wid, ep2))
        conn.commit()
    finally:
        conn.close()

    result = _run(client, str(wid), rule_config=CHAIN_CONFIG)
    findings = _findings(client, str(wid), result["id"])

    chain = [f for f in findings if f["rule_id"] == "trace_chain_broken"]
    fsr_f = [f for f in chain if f["target_external_xid"] == "xid-fsr-001"]
    assert fsr_f, "FSR-001 should be flagged as chain-broken"
    f = fsr_f[0]
    assert "downstream" in f["details"]["missing"] and f["details"]["expected"] == "ECU"

    topo = [f for f in findings if f["rule_id"] == "topology_unbound"]
    assert {f["target_external_xid"] for f in topo} == {"xid-ep-002"}
    assert topo[0]["details"]["part_type_sid"] == "PT_EP_VLAN"

    # 只跑单条规则
    single = _run(client, str(wid), rule_ids=["topology_unbound"], rule_config=CHAIN_CONFIG)
    single_findings = _findings(client, str(wid), single["id"])
    assert {f["rule_id"] for f in single_findings} == {"topology_unbound"}
    assert len(single_findings) == 1


def test_check_run_validation_and_404(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client)

    # 未知规则
    err = _assert_error(
        client.post(f"{API}/workspaces/{wid}/checks/run", json={"rule_ids": ["no_such_rule"]}),
        400,
        "unknown_rule_id",
    )
    assert err["details"]["unknown"] == ["no_such_rule"]
    assert "dangling_edge" in err["details"]["known"]

    # 空 body 默认全规则
    ok = _run(client, wid)
    assert ok["status"] == "succeeded"

    # 未知 workspace / run
    _assert_error(
        client.post(f"{API}/workspaces/{uuid.uuid4()}/checks/run", json={}),
        404,
        "workspace_not_found",
    )
    _assert_error(
        client.get(f"{API}/workspaces/{wid}/checks/runs/{uuid.uuid4()}"),
        404,
        "run_not_found",
    )
    # 非法请求体（extra forbidden）
    assert client.post(
        f"{API}/workspaces/{wid}/checks/run", json={"bogus": True}
    ).status_code == 422
