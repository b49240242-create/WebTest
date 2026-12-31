"""健康检查与基础框架验收用例（TASK-002）。"""
from __future__ import annotations

from app import __version__


def test_health_ok_with_sqlite(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {"status", "db_connected", "db_dialect", "version"}
    assert body["status"] == "ok"
    assert body["db_connected"] is True
    assert body["db_dialect"] == "sqlite"
    assert body["version"] == __version__


def test_health_degraded_when_db_unreachable(client, tmp_path, monkeypatch):
    # 指向一个“目录”，SQLite 无法打开 → 服务仍在线但 db_connected=False
    bad_dir = tmp_path / "not_a_db"
    bad_dir.mkdir()
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{bad_dir.as_posix()}")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["db_connected"] is False
        assert body["db_dialect"] == "sqlite"
    finally:
        get_settings.cache_clear()


def test_openapi_and_docs_reachable(client):
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    spec = openapi.json()
    assert "/api/v1/health" in spec["paths"]
    assert spec["info"]["version"] == __version__

    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "text/html" in docs.headers["content-type"]


def test_not_found_uses_unified_error_format(client):
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "not_found"
    assert body["error"]["message"]
    assert "details" in body["error"]
