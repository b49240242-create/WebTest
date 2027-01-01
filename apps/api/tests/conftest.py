"""pytest 公共夹具：每个用例使用独立的临时 SQLite 文件，避免相互污染。"""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[3]
SYNTHETIC_DEMO_SCRIPT = REPO_ROOT / "fixtures" / "synthetic_demo" / "generate_synthetic_demo.py"


@pytest.fixture()
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    db_file = (tmp_path / "test_webtest.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    from app.core.config import get_settings

    get_settings.cache_clear()

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


@pytest.fixture(scope="session")
def synthetic_demo_dir(tmp_path_factory) -> Path:
    """运行 TASK-005 夹具生成脚本，供后续导入器/追溯/检查测试直接引用。"""
    out_dir = tmp_path_factory.mktemp("synthetic_demo")
    result = subprocess.run(
        [sys.executable, str(SYNTHETIC_DEMO_SCRIPT), "--out-dir", str(out_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"synthetic demo generator failed: {result.stdout}\n{result.stderr}"
    return out_dir

@pytest.fixture()
def migrated_client(tmp_path, monkeypatch):
    """已执行 Alembic 迁移的测试客户端，返回 (TestClient, 目标 SQLite 路径)。"""
    from alembic import command
    from alembic.config import Config

    db_file = (tmp_path / "migrated_target.db").as_posix()
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "app" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")

    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))

    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        # TASK-018 起业务接口要求 JWT：首次登录自动引导创建管理员 admin/admin123
        login = test_client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "admin123"}
        )
        assert login.status_code == 200, login.text
        test_client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        yield test_client, Path(db_file)
    get_settings.cache_clear()
