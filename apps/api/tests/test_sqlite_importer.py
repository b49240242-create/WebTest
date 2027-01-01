"""TASK-006 验收：SQLite 快照只读导入器、Schema 探测、Adapter、幂等与错误拦截。"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import uuid

API = "/api/v1"
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.services.importer.sqlite_importer import (
    ALLOWED_EXTENSIONS,
    CHUNK_SIZE,
    connect_readonly,
    import_sqlite_snapshot,
    probe_sqlite_snapshot,
)

API_MIGRATIONS = Path(__file__).resolve().parents[1] / "app" / "migrations"
IMPORT_URL = "/api/v1/workspaces/import/sqlite"


def _upload(
    client,
    *,
    filename: str,
    content: bytes,
    adapter: dict | None = None,
    workspace_name: str | None = None,
):
    data: dict[str, str] = {}
    if adapter is not None:
        data["adapter"] = json.dumps(adapter)
    if workspace_name is not None:
        data["workspace_name"] = workspace_name
    return client.post(
        IMPORT_URL,
        files={"file": (filename, content, "application/octet-stream")},
        data=data,
    )


def _make_migrated_db(path: Path) -> str:
    cfg = Config()
    cfg.set_main_option("script_location", str(API_MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    command.upgrade(cfg, "head")
    return f"sqlite:///{path.as_posix()}"


def _assert_error(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == code
    return body["error"]


def test_probe_snapshot_schema_rows_and_foreign_keys(synthetic_demo_dir):
    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    manifest = json.loads((synthetic_demo_dir / "manifest.json").read_text(encoding="utf-8"))
    probe = probe_sqlite_snapshot(src)

    assert probe["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert probe["size_bytes"] == src.stat().st_size
    assert probe["table_count"] == 10
    assert probe["foreign_key_count"] == 25
    by_name = {table["name"]: table for table in probe["tables"]}
    assert set(by_name) == {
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
    }
    assert by_name["items"]["row_count"] == manifest["counts"]["items"]
    assert by_name["parts"]["row_count"] == manifest["counts"]["parts"]
    assert by_name["meta_obj_types"]["row_count"] == manifest["counts"]["obj_types"]
    assert probe["total_rows"] == sum(t["row_count"] for t in probe["tables"])
    item_fks = {(fk["from_column"], fk["target_table"], fk["target_column"]) for fk in by_name["items"]["foreign_keys"]}
    assert ("workspace_id", "workspaces", "id") in item_fks
    assert ("workspace_id", "meta_item_types", "sid") in item_fks or ("item_type_sid", "meta_item_types", "sid") in item_fks


def test_readonly_connection_rejects_writes(synthetic_demo_dir):
    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    conn = connect_readonly(src)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("CREATE TABLE should_not_exist (id INTEGER)")
    finally:
        conn.close()


def test_import_synthetic_snapshot_end_to_end(migrated_client, synthetic_demo_dir):
    client, db_path = migrated_client
    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    resp = _upload(client, filename="synthetic_demo.sqlite", content=src.read_bytes())
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert body["source_type"] == "sqlite"
    assert body["idempotent"] is False
    assert body["idempotent_hint"] is None
    assert body["filename"] == "synthetic_demo.sqlite"
    assert body["workspace_name"] == "Synthetic Demo Workspace"
    assert body["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert body["table_counts"] == {
        "workspaces": 1,
        "meta_obj_types": 10,
        "meta_item_types": 10,
        "meta_part_types": 8,
        "meta_attribute_types": 5,
        "meta_type_attributes": 8,
        "role_mappings": 10,
        "libraries": 2,
        "items": 48,
        "parts": 49,
    }
    assert body["unmapped_columns"] == {}
    assert body["unmapped_tables"] == []
    assert body["dangling_edge_count"] == 0
    assert body["dangling_edge_samples"] == []
    assert body["warnings"] == []
    assert body["duration_ms"] >= 0
    assert body["probe"]["table_count"] == 10
    assert body["probe"]["total_rows"] == probe_sqlite_snapshot(src)["total_rows"]

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 1
        ws = conn.execute("SELECT * FROM workspaces").fetchone()
        assert ws["id"] == body["workspace_id"].replace("-", "")
        assert ws["source_type"] == "sqlite"

        assert conn.execute("SELECT COUNT(*) FROM meta_obj_types").fetchone()[0] == 10
        assert conn.execute("SELECT COUNT(*) FROM meta_item_types").fetchone()[0] == 10
        assert conn.execute("SELECT COUNT(*) FROM meta_part_types").fetchone()[0] == 8
        assert conn.execute("SELECT COUNT(*) FROM meta_attribute_types").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM meta_type_attributes").fetchone()[0] == 8
        assert conn.execute("SELECT COUNT(*) FROM role_mappings").fetchone()[0] == 10
        assert conn.execute("SELECT COUNT(*) FROM libraries").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 48
        assert conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0] == 49
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        rvf_rows = conn.execute(
            "SELECT external_xid, desc_format, desc_plain, desc_raw_ref FROM items "
            "WHERE desc_format = 'rvf_binary' ORDER BY external_xid"
        ).fetchall()
        assert [r["external_xid"] for r in rvf_rows] == ["xid-ep-004", "xid-sg-005"]
        assert all(r["desc_plain"] is None and r["desc_raw_ref"] for r in rvf_rows)
        assert conn.execute(
            "SELECT COUNT(*) FROM items WHERE desc_plain IS NOT NULL AND desc_plain != ''"
        ).fetchone()[0] == 46

        path_rows = conn.execute(
            """
            WITH RECURSIVE walk(start_xid, xid, depth) AS (
                SELECT external_xid, external_xid, 0 FROM items WHERE item_type_sid = 'HARA'
                UNION ALL
                SELECT walk.start_xid, target.external_xid, walk.depth + 1
                FROM walk
                JOIN items owner ON owner.external_xid = walk.xid
                JOIN parts p ON p.owner_item_id = owner.id
                JOIN items target ON target.id = p.def_item_id
                WHERE walk.depth < 4
            )
            SELECT COUNT(DISTINCT start_xid) FROM walk
            WHERE xid IN (SELECT external_xid FROM items WHERE item_type_sid = 'ECU') AND depth = 4
            """
        ).fetchone()[0]
        assert path_rows == 4

        job = conn.execute("SELECT * FROM import_jobs").fetchone()
        assert job["id"] == body["job_id"].replace("-", "")
        assert job["workspace_id"] == ws["id"]
        assert job["status"] == "succeeded"
        assert job["progress"] == 100
        assert job["filename"] == "synthetic_demo.sqlite"
        assert job["stats_json"] is not None
        stats = json.loads(job["stats_json"])
        assert stats["table_counts"]["items"] == 48
    finally:
        conn.close()


def test_reimport_same_snapshot_is_idempotent(migrated_client, synthetic_demo_dir):
    client, db_path = migrated_client
    src = synthetic_demo_dir / "synthetic_demo.sqlite"

    first = _upload(client, filename="synthetic_demo.sqlite", content=src.read_bytes())
    assert first.status_code == 201
    first_body = first.json()

    second = _upload(client, filename="synthetic_demo.sqlite", content=src.read_bytes())
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert second_body["idempotent"] is True
    assert second_body["workspace_id"] == first_body["workspace_id"]
    assert "already imported" in second_body["idempotent_hint"]
    assert second_body["job_id"] != first_body["job_id"]
    assert second_body["table_counts"]["items"] == 48
    assert second_body["table_counts"]["parts"] == 49
    assert second_body["probe"]["table_count"] == 10
    assert any("already imported" in warning for warning in second_body["warnings"])

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 48
        assert conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0] == 49
        jobs = conn.execute("SELECT status, progress FROM import_jobs ORDER BY created_at").fetchall()
        assert jobs == [("succeeded", 100), ("succeeded", 100)]
    finally:
        conn.close()


def test_rejects_invalid_extension_and_empty_file(migrated_client):
    client, db_path = migrated_client

    resp = _upload(client, filename="snapshot.xml", content=b"<ModelExchange/>")
    error = _assert_error(resp, 400, "invalid_file_extension")
    assert error["details"]["allowed_extensions"] == sorted(ALLOWED_EXTENSIONS)

    resp = _upload(client, filename="noext", content=b"whatever")
    _assert_error(resp, 400, "invalid_file_extension")

    resp = _upload(client, filename="empty.sqlite", content=b"")
    _assert_error(resp, 400, "empty_upload")

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM import_jobs").fetchone()[0] == 0
    finally:
        conn.close()


def test_rejects_corrupted_sqlite_file(migrated_client):
    client, db_path = migrated_client
    resp = _upload(client, filename="broken.sqlite", content=b"this is not a sqlite database at all")
    error = _assert_error(resp, 400, "corrupt_sqlite_file")
    assert error["details"]["reason"] in {"invalid_header", "open_failed", "read_failed"}

    # 有合法 SQLite 头但内容是垃圾页
    truncated = b"SQLite format 3\x00" + b"\x00" * 512
    resp = _upload(client, filename="truncated.sqlite", content=truncated)
    error = _assert_error(resp, 400, "corrupt_sqlite_file")
    assert error["details"]["reason"] in {"open_failed", "read_failed", "invalid_header"}

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 0
    finally:
        conn.close()


def test_rejects_snapshot_missing_required_tables(migrated_client, tmp_path):
    client, db_path = migrated_client
    src = tmp_path / "missing_tables.sqlite"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE only_meta (sid TEXT PRIMARY KEY, name TEXT)")
    conn.commit()
    conn.close()

    resp = _upload(client, filename="missing_tables.sqlite", content=src.read_bytes())
    error = _assert_error(resp, 400, "missing_tables")
    assert set(error["details"]["missing_tables"]) == {
        "meta_obj_types",
        "meta_item_types",
        "meta_part_types",
        "items",
        "parts",
    }
    target = sqlite3.connect(db_path)
    try:
        assert target.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 0
    finally:
        target.close()


def _build_custom_adapter_snapshot(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE obj_types (sid TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE item_types (sid TEXT PRIMARY KEY, name TEXT, parent_sid TEXT);
        CREATE TABLE part_types (
            sid TEXT PRIMARY KEY, name TEXT,
            owner_item_type_sid TEXT, def_obj_type_sid TEXT
        );
        CREATE TABLE objects (
            id TEXT PRIMARY KEY, xid TEXT, type_sid TEXT, title TEXT, extra_note TEXT
        );
        CREATE TABLE links (
            id TEXT PRIMARY KEY, owner_id TEXT, def_id TEXT, type_sid TEXT
        );
        CREATE TABLE legacy_audit (id INTEGER PRIMARY KEY, note TEXT);
        """
    )
    conn.executemany("INSERT INTO obj_types VALUES (?, ?)", [("HARA", "Hazard"), ("SG", "Goal"), ("ECU", "Unit")])
    conn.executemany(
        "INSERT INTO item_types VALUES (?, ?, ?)",
        [
            ("CHILD", "Child Goal Type", "BASE"),  # 子类型先于父类型出现
            ("BASE", "Base Goal Type", None),
            ("HARA", "Hazard", None),
            ("SG", "Goal", None),
            ("ECU", "Unit", None),
        ],
    )
    conn.executemany(
        "INSERT INTO part_types VALUES (?, ?, ?, ?)",
        [
            ("PT_HARA_SG", "derives", "HARA", "SG"),
            ("PT_SG_ECU", "allocates", "SG", "ECU"),
        ],
    )
    conn.executemany(
        "INSERT INTO objects VALUES (?, ?, ?, ?, ?)",
        [
            ("o1", "legacy-1", "HARA", "Legacy hazard one", "note-a"),
            ("o2", "legacy-2", "SG", "Legacy goal two", "note-b"),
            ("o3", "legacy-3", "ECU", "Legacy unit three", None),
        ],
    )
    conn.executemany(
        "INSERT INTO links VALUES (?, ?, ?, ?)",
        [
            ("l1", "o1", "o2", "PT_HARA_SG"),
            ("l2", "o2", "o3", "PT_SG_ECU"),
            ("l3", "o1", "o-404", "PT_HARA_SG"),  # 目标缺失 → 悬空边（def_item_id 置空保留）
            ("l4", "o-999", "o2", "PT_HARA_SG"),  # owner 缺失 → 悬空边（跳过）
        ],
    )
    conn.execute("INSERT INTO legacy_audit VALUES (1, 'not mapped')")
    conn.commit()
    conn.close()


def test_custom_adapter_reports_unmapped_and_dangling(migrated_client, tmp_path):
    client, db_path = migrated_client
    src = tmp_path / "custom_adapter.sqlite"
    _build_custom_adapter_snapshot(src)
    adapter = {
        "tables": {
            "meta_obj_types": "obj_types",
            "meta_item_types": "item_types",
            "meta_part_types": "part_types",
            "items": "objects",
            "parts": "links",
        },
        "columns": {
            "meta_obj_types": {"sid": "sid", "name": "name"},
            "meta_item_types": {"sid": "sid", "name": "name"},
            "meta_part_types": {
                "sid": "sid",
                "name": "name",
                "owner_item_type_sid": "owner_item_type_sid",
                "def_obj_type_sid": "def_obj_type_sid",
            },
            "items": {"id": "id", "external_xid": "xid", "item_type_sid": "type_sid", "name": "title"},
            "parts": {
                "id": "id",
                "owner_item_id": "owner_id",
                "def_item_id": "def_id",
                "part_type_sid": "type_sid",
            },
        },
    }
    resp = _upload(
        client,
        filename="custom_adapter.sqlite",
        content=src.read_bytes(),
        adapter=adapter,
        workspace_name="Custom Adapter Demo",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["workspace_name"] == "Custom Adapter Demo"
    assert body["table_counts"] == {
        "workspaces": 1,
        "meta_obj_types": 3,
        "meta_item_types": 5,
        "meta_part_types": 2,
        "meta_attribute_types": 0,
        "meta_type_attributes": 0,
        "role_mappings": 0,
        "libraries": 0,
        "items": 3,
        "parts": 3,
    }
    assert body["unmapped_columns"] == {"objects": ["extra_note"]}
    assert body["unmapped_tables"] == ["legacy_audit"]
    assert body["dangling_edge_count"] == 2
    reasons = {sample["reason"] for sample in body["dangling_edge_samples"]}
    assert reasons == {"missing_owner", "missing_target"}
    assert any("dangling" in warning for warning in body["warnings"])

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        items = conn.execute("SELECT * FROM items ORDER BY external_xid").fetchall()
        assert [row["external_xid"] for row in items] == ["legacy-1", "legacy-2", "legacy-3"]
        parts = conn.execute("SELECT * FROM parts").fetchall()
        assert len(parts) == 3
        assert sum(1 for p in parts if p["def_item_id"] is None) == 1
        # 重新映射后的主键与源库 ID 不同
        assert {row["id"] for row in items}.isdisjoint({"o1", "o2", "o3"})
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
    # 延迟回填的自引用父类型关系
    hierarchy = sqlite3.connect(db_path)
    try:
        rows = dict(
            hierarchy.execute(
                "SELECT sid, parent_sid FROM meta_item_types WHERE sid IN ('CHILD', 'BASE')"
            ).fetchall()
        )
        assert rows == {"CHILD": "BASE", "BASE": None}
    finally:
        hierarchy.close()


def test_library_parent_links_are_remapped(migrated_client, synthetic_demo_dir, tmp_path):
    client, db_path = migrated_client
    src = tmp_path / "with_library_parent.sqlite"
    shutil.copyfile(synthetic_demo_dir / "synthetic_demo.sqlite", src)
    conn = sqlite3.connect(src)
    conn.execute(
        "UPDATE libraries SET parent_id = (SELECT id FROM libraries WHERE name = 'Safety Library') "
        "WHERE name = 'SOA Library'"
    )
    conn.commit()
    conn.close()

    resp = _upload(client, filename="with_library_parent.sqlite", content=src.read_bytes())
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["table_counts"]["libraries"] == 2
    assert body["dangling_edge_count"] == 0

    target = sqlite3.connect(db_path)
    try:
        rows = target.execute(
            "SELECT child.name, parent.name FROM libraries child "
            "JOIN libraries parent ON child.parent_id = parent.id"
        ).fetchall()
        assert rows == [("SOA Library", "Safety Library")]
        assert target.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        target.close()


def test_invalid_adapter_config_is_rejected(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    src = synthetic_demo_dir / "synthetic_demo.sqlite"

    resp = _upload(client, filename="snap.sqlite", content=src.read_bytes(), adapter={"tables": {"nope": "x"}})
    _assert_error(resp, 400, "invalid_adapter_config")

    resp = client.post(
        IMPORT_URL,
        files={"file": ("snap.sqlite", src.read_bytes(), "application/octet-stream")},
        data={"adapter": "{not-json"},
    )
    _assert_error(resp, 400, "invalid_adapter_config")


def test_chunked_progress_updates_and_batching(tmp_path, synthetic_demo_dir):
    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    assert CHUNK_SIZE == 1000
    db_url = _make_migrated_db(tmp_path / "chunk_target.db")
    events: list[tuple[int, str]] = []

    summary = import_sqlite_snapshot(
        source_path=src,
        original_filename="synthetic_demo.sqlite",
        database_url=db_url,
        chunk_size=5,
        progress_callback=lambda progress, table: events.append((progress, table)),
    )
    assert summary["table_counts"]["items"] == 48
    assert summary["table_counts"]["parts"] == 49
    # 48 items / 5 = 10 个 chunk，至少产生多条进度事件
    assert len(events) > 10
    progresses = [p for p, _ in events]
    assert progresses == sorted(progresses)
    assert max(progresses) <= 99
    assert {"items", "parts"}.issubset({table for _, table in events})

    conn = sqlite3.connect(db_url.replace("sqlite:///", "", 1))
    try:
        progress, status = conn.execute("SELECT progress, status FROM import_jobs").fetchone()
        assert (progress, status) == (100, "succeeded")
    finally:
        conn.close()


def test_progress_callback_for_duplicate_does_not_rewrite(migrated_client, synthetic_demo_dir):
    client, db_path = migrated_client
    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    assert _upload(client, filename="synthetic_demo.sqlite", content=src.read_bytes()).status_code == 201
    second = _upload(client, filename="synthetic_demo.sqlite", content=src.read_bytes())
    assert second.status_code == 200
    assert second.json()["idempotent"] is True
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM import_jobs WHERE status='succeeded'").fetchone()[0] == 2
    finally:
        conn.close()


def test_upload_size_limit(migrated_client, synthetic_demo_dir, monkeypatch):
    client, _ = migrated_client
    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    monkeypatch.setenv("MAX_UPLOAD_MB", "0")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        resp = _upload(client, filename="synthetic_demo.sqlite", content=src.read_bytes())
        _assert_error(resp, 413, "payload_too_large")
    finally:
        get_settings.cache_clear()


def test_async_import_mode_with_progress(migrated_client, synthetic_demo_dir):
    """mode=async 返回 202 + job_id；轮询状态直到 succeeded，进度与摘要可查。"""
    import time

    src = synthetic_demo_dir / "synthetic_demo.sqlite"
    resp = client_post_async(migrated_client[0], "sqlite", src)
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]
    assert resp.json()["status"] == "pending"

    # 轮询直到终态（夹具很小，一般 <2s）
    final = None
    for _ in range(50):
        status_resp = migrated_client[0].get(f"{API}/import-jobs/{job_id}")
        assert status_resp.status_code == 200, status_resp.text
        body = status_resp.json()
        if body["status"] in ("succeeded", "failed"):
            final = body
            break
        time.sleep(0.2)
    assert final is not None and final["status"] == "succeeded", final
    assert final["progress"] == 100
    assert final["workspace_id"]
    assert final["stats_json"]["table_counts"]["items"] == 48
    # SSE 端点至少能建立连接并给出终态事件
    with migrated_client[0].stream("GET", f"{API}/import-jobs/{job_id}/events") as sse:
        events = []
        for line in sse.iter_lines():
            if line.startswith("event:"):
                events.append(line.split(":", 1)[1].strip())
            if events and events[-1] in ("done", "failed"):
                break
    assert events[-1] == "done"

    # 未知 job 404
    ghost = uuid.uuid4()
    r = migrated_client[0].get(f"{API}/import-jobs/{ghost}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "import_job_not_found"


def client_post_async(client, kind: str, src: Path):
    filename = "synthetic_demo.sqlite" if kind == "sqlite" else "model_exchange_demo.xml"
    mime = "application/octet-stream" if kind == "sqlite" else "application/xml"
    return client.post(
        f"{API}/workspaces/import/{kind}",
        files={"file": (filename, src.read_bytes(), mime)},
        data={"mode": "async"},
    )


def test_async_import_xml_mode(migrated_client, synthetic_demo_dir):
    """XML 异步导入同样走 202 + job_id + 终态 succeeded，RVF 告警保留在 warnings_json。"""
    import time

    client, _ = migrated_client
    src = synthetic_demo_dir / "model_exchange_demo.xml"
    resp = client.post(
        f"{API}/workspaces/import/xml",
        files={"file": ("model_exchange_demo.xml", src.read_bytes(), "application/xml")},
        data={"mode": "async"},
    )
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]

    final = None
    for _ in range(50):
        body = client.get(f"{API}/import-jobs/{job_id}").json()
        if body["status"] in ("succeeded", "failed"):
            final = body
            break
        time.sleep(0.2)
    assert final and final["status"] == "succeeded", final
    assert final["stats_json"]["rvf_binary_count"] == 2
    assert final["warnings_json"]
