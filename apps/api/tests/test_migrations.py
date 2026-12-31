"""TASK-004 验收：Schema 迁移往返、模型/迁移一致性、关键约束与 PostgreSQL DDL 编译。"""
from __future__ import annotations

import io
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError

from app.models import Base, Item

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = API_ROOT / "app" / "migrations"

EXPECTED_TABLES = {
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
    "issues",
    "issue_refs",
    "view_configs",
    "consistency_runs",
    "consistency_findings",
    "audit_logs",
    "import_jobs",
    "users",
    "groups",
    "group_members",
    "library_acls",
}

REQUIRED_ITEM_COLUMNS = {
    "lineage_id",
    "version_num",
    "status",
    "is_frozen",
    "desc_format",
    "desc_plain",
}


def _alembic_config(db_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", MIGRATIONS_DIR.as_posix())
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def migrated_sqlite(tmp_path) -> str:
    db_file = (tmp_path / "migrated.db").as_posix()
    url = f"sqlite:///{db_file}"
    command.upgrade(_alembic_config(url), "head")
    return url


def test_upgrade_head_and_downgrade_base_on_empty_sqlite(tmp_path):
    db_file = (tmp_path / "empty.db").as_posix()
    url = f"sqlite:///{db_file}"
    cfg = _alembic_config(url)

    command.upgrade(cfg, "head")
    engine = create_engine(url)
    insp = inspect(engine)
    tables = set(insp.get_table_names()) - {"alembic_version"}
    assert tables == EXPECTED_TABLES
    assert REQUIRED_ITEM_COLUMNS <= {c["name"] for c in insp.get_columns("items")}
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == (
            "0001_initial_schema"
        )
    engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(url)
    remaining = set(inspect(engine).get_table_names()) - {"alembic_version"}
    assert remaining == set()
    engine.dispose()


def test_migrated_schema_matches_orm_metadata(migrated_sqlite):
    engine = create_engine(migrated_sqlite)
    insp = inspect(engine)
    migrated_tables = set(insp.get_table_names()) - {"alembic_version"}
    assert migrated_tables == set(Base.metadata.tables.keys())
    for table_name in sorted(migrated_tables):
        db_cols = {c["name"] for c in insp.get_columns(table_name)}
        model_cols = {c.name for c in Base.metadata.tables[table_name].columns}
        assert db_cols == model_cols, f"column drift on {table_name}"
    engine.dispose()


def test_model_integer_defaults_compile_for_postgresql():
    """回归：整数列不得误用布尔 server_default（如 sort_order 曾写成 false()）。"""
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateTable

    ddl = str(
        CreateTable(Base.metadata.tables["meta_type_attributes"]).compile(
            dialect=postgresql.dialect()
        )
    )
    sort_line = next(line for line in ddl.splitlines() if "sort_order" in line)
    assert "DEFAULT 0" in sort_line
    assert "false" not in sort_line.lower()

    parts_ddl = str(
        CreateTable(Base.metadata.tables["parts"]).compile(dialect=postgresql.dialect())
    )
    parts_sort = next(line for line in parts_ddl.splitlines() if "sort_order" in line)
    assert "false" not in parts_sort.lower()


def test_core_composite_indexes_exist(migrated_sqlite):
    engine = create_engine(migrated_sqlite)
    insp = inspect(engine)
    part_indexes = {i["name"]: tuple(i["column_names"]) for i in insp.get_indexes("parts")}
    assert part_indexes["ix_parts_owner_out"] == (
        "workspace_id",
        "owner_item_id",
        "part_type_sid",
    )
    assert part_indexes["ix_parts_def_in"] == (
        "workspace_id",
        "def_item_id",
        "part_type_sid",
    )
    item_indexes = {i["name"]: i for i in insp.get_indexes("items")}
    assert item_indexes["ix_items_workspace_item_type"]["column_names"] == [
        "workspace_id",
        "item_type_sid",
    ]
    assert item_indexes["ix_items_workspace_lineage"]["column_names"] == [
        "workspace_id",
        "lineage_id",
    ]
    assert item_indexes["ix_items_workspace_name"]["column_names"] == ["workspace_id", "name"]
    assert item_indexes["uq_items_lineage_latest"]["unique"] == 1
    engine.dispose()


def test_only_one_latest_version_per_lineage(migrated_sqlite):
    engine = create_engine(migrated_sqlite, future=True)
    ws_id, lineage_id = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO workspaces (id, name, source_type, schema_version) "
                "VALUES (:id, 'demo', 'native', '1')"
            ),
            {"id": ws_id.hex},
        )
        conn.execute(
            sa.text(
                "INSERT INTO meta_obj_types (id, workspace_id, sid, name) "
                "VALUES (:id, :ws, 'OBJ', 'ObjectType')"
            ),
            {"id": uuid.uuid4().hex, "ws": ws_id.hex},
        )
        conn.execute(
            sa.text(
                "INSERT INTO meta_item_types (id, workspace_id, sid, name) "
                "VALUES (:id, :ws, 'SWC', 'SoftwareComponent')"
            ),
            {"id": uuid.uuid4().hex, "ws": ws_id.hex},
        )

    def insert_item(xid: str, version_num: int, is_latest: bool) -> None:
        with engine.begin() as conn:
            conn.execute(
                Item.__table__.insert().values(
                    id=uuid.uuid4(),
                    workspace_id=ws_id,
                    external_xid=xid,
                    lineage_id=lineage_id,
                    item_type_sid="SWC",
                    name=f"Item {xid}",
                    version_label=str(version_num),
                    version_num=version_num,
                    is_latest=is_latest,
                )
            )

    insert_item("xid-1", 1, True)
    with pytest.raises(IntegrityError):
        insert_item("xid-2", 2, True)  # 同一 lineage 第二个 is_latest → 违反部分唯一索引

    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE items SET is_latest = 0 WHERE external_xid = 'xid-1'")
        )
    insert_item("xid-2", 2, True)
    engine.dispose()


def test_offline_postgresql_ddl_compiles():
    """不连接数据库，验证迁移能在 PostgreSQL 方言下生成合法 DDL。"""
    cfg = _alembic_config("postgresql+psycopg://webtest:webtest@localhost:5432/webtest")
    buffer = io.StringIO()
    cfg.output_buffer = buffer
    command.upgrade(cfg, "head", sql=True)
    ddl = buffer.getvalue()

    assert "CREATE TABLE items" in ddl
    assert "JSONB" in ddl
    assert "DEFAULT true" in ddl and "DEFAULT false" in ddl
    assert "USING gin (attributes jsonb_path_ops)" in ddl
    assert "CREATE UNIQUE INDEX uq_items_lineage_latest ON items (lineage_id) WHERE is_latest" in ddl
    assert "FOREIGN KEY(workspace_id, item_type_sid) REFERENCES meta_item_types" in ddl
    assert "creation of GIN" not in ddl  # sanity: no accidental extension SQL

    buffer.seek(0)
    buffer.truncate(0)
    command.downgrade(cfg, "0001_initial_schema:base", sql=True)
    down = buffer.getvalue()
    assert "DROP TABLE items" in down
    assert "DROP INDEX ix_items_attributes_gin" in down
