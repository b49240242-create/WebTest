"""TASK-005 验收：脱敏合成夹具生成脚本与产物一致性。"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from app.models import Base

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_DIR = REPO_ROOT / "fixtures" / "synthetic_demo"
SCRIPT = FIXTURE_DIR / "generate_synthetic_demo.py"

SNAPSHOT_TABLES = (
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

RVF_XIDS = {"xid-sg-005", "xid-ep-004"}
EXPECTED_CHAIN_EDGES = {
    "HARA": (["PT_HARA_SG", "PT_SG_FSC", "PT_FSC_FSR", "PT_FSR_ECU"], "ECU"),
    "SVC": (["PT_SVC_IFC", "PT_IFC_EP", "PT_EP_VLAN", "PT_VLAN_CTRL"], "CTRL"),
}


def _run_generator(out_dir: Path) -> Path:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--out-dir", str(out_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"generator failed: {result.stdout}\n{result.stderr}"
    return out_dir


def _dump_sqlite(path: Path) -> str:
    conn = sqlite3.connect(path)
    try:
        return "\n".join(conn.iterdump())
    finally:
        conn.close()


def test_generator_is_deterministic_and_committed_artifacts_are_fresh(tmp_path):
    first = _run_generator(tmp_path / "a")
    second = _run_generator(tmp_path / "b")

    for name in ("model_exchange_demo.xml", "roles.json", "manifest.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes(), f"non-deterministic {name}"
        committed = FIXTURE_DIR / name
        assert committed.exists(), f"missing committed fixture artifact {name}"
        assert committed.read_bytes() == (first / name).read_bytes(), (
            f"committed {name} is stale; run fixtures/synthetic_demo/generate_synthetic_demo.py"
        )
    assert _dump_sqlite(first / "synthetic_demo.sqlite") == _dump_sqlite(
        second / "synthetic_demo.sqlite"
    )


def test_xml_sample_structure_counts_and_rvf_descriptions(synthetic_demo_dir):
    root = ET.parse(synthetic_demo_dir / "model_exchange_demo.xml").getroot()
    assert root.tag == "ModelExchange"

    config = root.find("Info/ExportConfig")
    assert config is not None
    assert config.findtext("IncludePlainDescriptionsValue") == "True"
    assert config.findtext("IncludeBinaryDescriptionsValue") == "True"

    meta = root.find("Meta")
    assert len(meta.findall("ObjTypes/ObjType")) == 10
    assert len(meta.findall("ItemTypes/ItemType")) == 10
    assert len(meta.findall("PartTypes/PartType")) == 8
    assert len(meta.findall("AttributeTypes/AttributeType")) == 5

    asil = next(
        a for a in meta.findall("AttributeTypes/AttributeType") if a.get("sid") == "AT_ASIL"
    )
    assert [v.text for v in asil.findall("EnumValues/EnumValue")] == ["QM", "A", "B", "C", "D"]

    items = root.findall("Items/Item")
    assert len(items) == 48
    assert len({item.get("xid") for item in items}) == 48

    binary_only: set[str] = set()
    plain_count = 0
    part_count = 0
    for item in items:
        description = item.find("Description")
        assert description is not None
        plain = description.find("Plain")
        binary = description.find("Binary")
        if plain is None:
            assert binary is not None and binary.text, item.get("xid")
            assert binary.get("encoding") == "base64"
            binary_only.add(item.get("xid"))
        else:
            assert plain.text and plain.text.strip(), item.get("xid")
            assert binary is None
            plain_count += 1
        part_count += len(item.findall("Parts/Part"))

    assert binary_only == RVF_XIDS
    assert plain_count == 46
    assert part_count == 49


def test_xml_meta_model_edges_match_item_types(synthetic_demo_dir):
    root = ET.parse(synthetic_demo_dir / "model_exchange_demo.xml").getroot()
    item_type = {i.get("xid"): i.get("typeSid") for i in root.findall("Items/Item")}
    part_types = {
        p.get("sid"): (p.get("ownerTypeSid"), p.get("defObjTypeSid"))
        for p in root.findall("Meta/PartTypes/PartType")
    }
    counts: dict[str, int] = {}
    for item in root.findall("Items/Item"):
        for part in item.findall("Parts/Part"):
            pt = part.get("partTypeSid")
            owner_type, def_type = part_types[pt]
            assert item_type[item.get("xid")] == owner_type
            assert item_type[part.get("defXid")] == def_type
            counts[pt] = counts.get(pt, 0) + 1
    assert counts == {
        "PT_HARA_SG": 6,
        "PT_SG_FSC": 6,
        "PT_FSC_FSR": 10,
        "PT_FSR_ECU": 10,
        "PT_SVC_IFC": 4,
        "PT_IFC_EP": 5,
        "PT_EP_VLAN": 5,
        "PT_VLAN_CTRL": 3,
    }


def test_sqlite_snapshot_counts_schema_and_chain_reachability(synthetic_demo_dir):
    db_path = synthetic_demo_dir / "synthetic_demo.sqlite"
    manifest = json.loads((synthetic_demo_dir / "manifest.json").read_text(encoding="utf-8"))
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        # 表结构列集合与 ORM 完全一致，后续导入器可直接引用
        for table in SNAPSHOT_TABLES:
            columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            expected = set(Base.metadata.tables[table].columns.keys())
            assert columns == expected, f"column drift on snapshot table {table}"

        counts = manifest["counts"]
        for table, key in (
            ("workspaces", None),
            ("meta_obj_types", "obj_types"),
            ("meta_item_types", "item_types"),
            ("meta_part_types", "part_types"),
            ("meta_attribute_types", "attribute_types"),
            ("meta_type_attributes", "type_attribute_bindings"),
            ("role_mappings", "role_mappings"),
            ("libraries", "libraries"),
            ("items", "items"),
            ("parts", "parts"),
        ):
            total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if key is not None:
                assert total == counts[key], table

        rvf_rows = conn.execute(
            "SELECT external_xid, desc_plain, desc_raw_ref FROM items WHERE desc_format = 'rvf_binary'"
        ).fetchall()
        assert {row["external_xid"] for row in rvf_rows} == RVF_XIDS
        assert all(row["desc_plain"] is None and row["desc_raw_ref"] for row in rvf_rows)
        assert conn.execute(
            "SELECT COUNT(*) FROM items WHERE desc_format = 'plain' AND desc_plain IS NOT NULL"
        ).fetchone()[0] == 46
        assert conn.execute(
            "SELECT COUNT(*) FROM items WHERE desc_format NOT IN ('plain', 'rvf_binary')"
        ).fetchone()[0] == 0

        # 角色映射目标均为存在的 ItemType / ObjType
        type_sids = {row["sid"] for row in conn.execute("SELECT sid FROM meta_item_types")}
        obj_sids = {row["sid"] for row in conn.execute("SELECT sid FROM meta_obj_types")}
        for row in conn.execute("SELECT logical_role, target_sid FROM role_mappings"):
            assert row["target_sid"] in type_sids | obj_sids, row["logical_role"]
        roles = json.loads((synthetic_demo_dir / "roles.json").read_text(encoding="utf-8"))
        assert len(roles["roles"]) == counts["role_mappings"]

        # 两条链路均可从起点类型沿 PartType 走到终点类型
        items = {
            row["id"]: row for row in conn.execute("SELECT id, external_xid, item_type_sid FROM items")
        }
        outgoing: dict[str, list[tuple[str, str]]] = {}
        for row in conn.execute(
            "SELECT owner_item_id, def_item_id, part_type_sid FROM parts"
        ):
            def_xid = items[row["def_item_id"]]["external_xid"]
            outgoing.setdefault(row["owner_item_id"], []).append((row["part_type_sid"], def_xid))
        xid_to_id = {row["external_xid"]: row["id"] for row in items.values()}
        xid_to_type = {row["external_xid"]: row["item_type_sid"] for row in items.values()}

        def reaches(start_type: str, edge_types: list[str]) -> list[str]:
            frontier = [xid for xid, t in xid_to_type.items() if t == start_type]
            assert frontier, f"no items of start type {start_type}"
            for edge_type in edge_types:
                next_frontier: set[str] = set()
                for xid in frontier:
                    for pt, def_xid in outgoing.get(xid_to_id[xid], []):
                        if pt == edge_type:
                            next_frontier.add(def_xid)
                frontier = sorted(next_frontier)
                assert frontier, f"chain broken at {edge_type}"
            return frontier

        for start_type, (edge_types, end_type) in EXPECTED_CHAIN_EDGES.items():
            ends = reaches(start_type, edge_types)
            assert ends and all(xid_to_type[xid] == end_type for xid in ends)

        # 两条已知链路的重叠验证：sg-005（RVF 二进制）与 ep-004（RVF 二进制）均在链路中
        assert xid_to_type["xid-sg-005"] == "SG"
        assert xid_to_type["xid-ep-004"] == "EP"
        assert any(pt == "PT_SG_FSC" and def_xid == "xid-fsc-005" for pt, def_xid in outgoing[xid_to_id["xid-sg-005"]])
        assert any(pt == "PT_IFC_EP" and def_xid == "xid-ep-004" for pt, def_xid in outgoing[xid_to_id["xid-ifc-003"]])
    finally:
        conn.close()
