"""TASK-015 验收：Grid 矩阵扩展字段 + Excel 导出（表头样式/筛选器/元数据工作表）。"""
from __future__ import annotations

import io

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from tests.test_meta_workspace_api import _import_sqlite

API = "/api/v1"


def _find_wid(client: TestClient, name: str) -> str:
    body = client.get(f"{API}/workspaces?limit=200").json()
    return next(item["id"] for item in body["items"] if item["name"] == name)


def _export(client: TestClient, wid: str, payload: dict):
    return client.post(f"{API}/workspaces/{wid}/export/excel", json=payload)


def test_items_include_counts_enrichment(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    resp = client.get(f"{API}/workspaces/{wid}/items", params={"limit": 200, "include_counts": True})
    assert resp.status_code == 200, resp.text
    rows = resp.json()["items"]
    sg_rows = [r for r in rows if r["item_type_sid"] == "SG"]
    assert sg_rows and all(r["attributes"] is not None for r in sg_rows)
    # SG 的 AT_ASIL 属性值出现在字符串化 attributes 中
    assert any(r["attributes"].get("AT_ASIL") in {"B", "C", "D"} for r in sg_rows)
    # 计数字段为非负整数（SG 至少有下行 FSC 边）
    assert all(isinstance(r["outgoing_total"], int) and r["outgoing_total"] >= 0 for r in rows)
    assert any(r["incoming_total"] > 0 for r in rows)


def test_export_excel_basic_structure(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    payload = {
        "item_type_sid": "SG",
        "title": "Safety Goals Matrix",
        "columns": [
            {"kind": "field", "key": "external_xid"},
            {"kind": "field", "key": "name"},
            {"kind": "field", "key": "status"},
            {"kind": "attribute", "key": "AT_ASIL", "header": "ASIL"},
            {"kind": "count", "key": "outgoing_total", "header": "Refined By"},
            {"kind": "count", "key": "incoming_total"},
        ],
    }
    resp = _export(client, wid, payload)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "attachment" in resp.headers["content-disposition"]

    wb = load_workbook(io.BytesIO(resp.content))
    assert wb.sheetnames == ["Items", "Metadata"]

    ws = wb["Items"]
    headers = [c.value for c in ws[1]]
    assert headers == ["External ID", "Name", "Status", "ASIL", "Refined By", "Incoming Edges"]
    # 表头样式：加粗 + 填充
    assert ws["A1"].font.bold is True
    assert ws["A1"].fill.fgColor.rgb in {"001F2937", "FF1F2937"}
    # 自动筛选覆盖表头到最后一行、最后一列
    assert ws.auto_filter.ref == "A1:F7"
    # 冻结首行
    assert ws.freeze_panes == "A2"
    # 数据行：6 个 SG
    assert ws.max_row == 7
    # ASIL 列值来自属性
    asil_values = {ws.cell(row=r, column=4).value for r in range(2, 8)}
    assert asil_values <= {"B", "C", "D"} and asil_values
    # 计数列为整数
    assert all(isinstance(ws.cell(row=r, column=5).value, int) for r in range(2, 8))

    meta = wb["Metadata"]
    kv = {meta.cell(row=r, column=1).value: meta.cell(row=r, column=2).value for r in range(3, meta.max_row + 1)}
    assert kv["Title"] == "Safety Goals Matrix"
    assert kv["Workspace"] == "SQLite Demo"
    assert kv["Row Count"] == "6"
    assert kv["Filter: item_type_sid"] == "SG"
    assert kv["Filter: status"] == "(all)"
    assert kv["Column 04"] == "ASIL (attribute:AT_ASIL)"
    assert kv["Source"].startswith("webtest")


def test_export_excel_q_filter_and_truncation_warning(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    payload = {
        "q": "sg-",
        "max_rows": 3,
        "columns": [{"kind": "field", "key": "external_xid"}, {"kind": "field", "key": "name"}],
    }
    resp = _export(client, wid, payload)
    assert resp.status_code == 200, resp.text
    wb = load_workbook(io.BytesIO(resp.content))
    ws = wb["Items"]
    assert ws.max_row == 4  # 表头 + 3 行
    meta = wb["Metadata"]
    kv = {meta.cell(row=r, column=1).value: meta.cell(row=r, column=2).value for r in range(3, meta.max_row + 1)}
    assert kv["Truncated"] == "true"
    warnings = [v for k, v in kv.items() if k and k.startswith("Warning")]
    assert any("truncated" in w.lower() for w in warnings)


def test_export_excel_empty_result(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    payload = {
        "q": "no-such-item-xyz",
        "columns": [{"kind": "field", "key": "name"}],
    }
    resp = _export(client, wid, payload)
    assert resp.status_code == 200, resp.text
    wb = load_workbook(io.BytesIO(resp.content))
    ws = wb["Items"]
    assert ws.max_row == 1  # 仅表头
    assert ws["A1"].value == "Name"
    assert wb["Metadata"]["B7"].value == "0"  # Row Count


def test_export_validation_errors(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    # 非法 field key
    resp = _export(client, wid, {"columns": [{"kind": "field", "key": "not_a_field"}]})
    assert resp.status_code == 422
    assert "not_a_field" in resp.text

    # 非法 count key
    resp = _export(client, wid, {"columns": [{"kind": "count", "key": "weird_count"}]})
    assert resp.status_code == 422

    # 非法 status
    resp = _export(
        client,
        wid,
        {"status": "no-such-status", "columns": [{"kind": "field", "key": "name"}]},
    )
    assert resp.status_code == 400

    # 未绑定的属性列 → 200 但 Metadata 含告警
    resp = _export(
        client,
        wid,
        {
            "item_type_sid": "SG",
            "columns": [
                {"kind": "field", "key": "name"},
                {"kind": "attribute", "key": "AT_VLAN_ID"},
            ],
        },
    )
    assert resp.status_code == 200
    wb = load_workbook(io.BytesIO(resp.content))
    meta = wb["Metadata"]
    warnings = [v for k, v in
                ((meta.cell(row=r, column=1).value, meta.cell(row=r, column=2).value)
                 for r in range(3, meta.max_row + 1))
                if k and k.startswith("Warning")]
    assert any("AT_VLAN_ID" in w for w in warnings)
