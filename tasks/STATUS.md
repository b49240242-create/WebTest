# 任务状态看板

> 维护规则见 `docs/conventions.md` §3：开工前改 `In Progress`，提交推送后改 `Review` 并附说明，审查通过后改 `Done`。
> 状态枚举：`Todo` / `In Progress` / `Review` / `Done` / `Blocked`。

## 总览

| 编号 | 任务 | 依赖 | 分支 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- |
| TASK-001 | Monorepo 骨架、`.gitignore` 与 Docker Compose | - | `feat/task-001-skeleton` | Done | PR #1，merge `996c7bb` |
| TASK-002 | 后端 FastAPI 基础框架、配置与健康检查 | TASK-001 | `feat/task-002-fastapi` | Done | PR #2，squash 合并 main `739dea7` |
| TASK-003 | 前端 Vite + React + TS + OpenAPI 类型链路 | TASK-001, 002 | `feat/task-003-web` | Done | PR #3，squash 合并 main `f841490` |
| TASK-004 | 核心数据库 Schema 与 Alembic 初始迁移 | TASK-002 | `feat/task-004-schema` | Review | 21 张表 + 初始迁移 `0001_initial_schema`；pytest 9 passed；待审查 |
| TASK-005 | 脱敏合成测试夹具生成脚本（`synthetic_demo`） | TASK-004 | - | Todo | |
| TASK-006 | SQLite 快照只读导入器与 Schema 探测 | TASK-004, 005 | - | Todo | |
| TASK-007 | ModelExchange XML 流式导入器（含 RVF 告警标记） | TASK-004, 005 | - | Todo | |
| TASK-008 | Workspace / 元模型 / 角色映射 API | TASK-004 | - | Todo | |
| TASK-009 | Item / 树懒加载 / 反向引用 / 模糊搜索 API | TASK-004, 008 | - | Todo | |
| TASK-010 | 多跳追溯与路径查询引擎（递归 CTE + 防环） | TASK-009 | - | Todo | |
| TASK-011 | 一致性检查引擎与预置规则包 | TASK-008, 009 | - | Todo | |
| TASK-012 | 前端三栏工作台壳体、ErrorBoundary 与路由 | TASK-003 | - | Todo | |
| TASK-013 | Overview 仪表盘与异步导入弹窗（SSE 进度） | TASK-006, 007, 012 | - | Todo | |
| TASK-014 | 虚拟化结构树、动态属性面板与 RVF 提示 | TASK-009, 012 | - | Todo | |
| TASK-015 | Configurable Grid 矩阵视图与 Excel 导出 | TASK-009, 012 | - | Todo | |
| TASK-016 | 端到端追溯图谱画布（React Flow + ELKjs） | TASK-010, 012 | - | Todo | |
| TASK-017 | SOA 与网络拓扑全链路视图 + 联动定位 | TASK-010, 016 | - | Todo | |
| TASK-018 | 认证/Library ACL、版本化编辑发布与审计日志 | TASK-009, 014 | - | Todo | |

## 交接记录

### TASK-001 → Review

**完成了什么**

- 建立 Monorepo 目录骨架：`apps/api/app/{core,models,schemas,api/v1,services/{importer,query,checker,export},migrations}`、`apps/api/tests`、`apps/web/src/{api,components,pages,stores}`、`apps/web/tests`、`fixtures/synthetic_demo`，均以 `.gitkeep` 占位。
- 新增 `.gitignore`（覆盖 `*.sqlite`、`*.db`、`model-export*.xml`、`*.gridview.xml`、`*.graphview.xml`、`data/`、`.env`、`node_modules/`、`dist/`、`.venv/`、`__pycache__/` 等）。
- 新增 `.gitattributes`（统一 LF，避免 Windows 换行噪音）。
- 新增 `.env.example`（Postgres / API / 前端 / 认证占位变量，无真实密钥）。
- 新增 `docker-compose.yml`：项目名 `webtest`，`postgres:16` + `api` + `web`，含健康检查、依赖顺序与两个命名卷 `pgdata`、`uploads`。
- 新增 `apps/api/Dockerfile`、`apps/web/Dockerfile` 占位文件（TASK-002 / TASK-003 替换）。
- 更新 `README.md`；新增本 `tasks/STATUS.md`。
- 复审整改：同步 main 的中性化文档（`docs/architecture.md`、`docs/conventions.md`、`tasks/tasks.md`）；清理本分支文件中的旧产品命名，统一中性名 `webtest`；README 仓库可见性标注改为 **Public**；`.env.example` 与 `docker-compose.yml` 的默认 `POSTGRES_PASSWORD` 统一为 `webtest`。

**未覆盖 / 边界**

- 本机未安装 Docker Desktop，未能执行 `docker compose config`；已改用 compose-spec 官方 JSON Schema 对 `docker-compose.yml` 做结构校验，并在有 Docker 的机器上补跑 `docker compose config`。
- 占位 Dockerfile 仅用于保证 build context 有效，`docker compose build` 在 TASK-002/003 前不代表最终镜像。
- `apps/api`、`apps/web` 尚无 `pyproject.toml` / `package.json`，属 TASK-002/003 范围。

**如何验证**

```bash
cd WebTest
git check-ignore -v --no-index data/x.sqlite a.db model-export.xml model-export-2026.xml .env node_modules/x dist/x .venv/x __pycache__/x.pyc
python -c "import yaml,sys; yaml.safe_load(open('docker-compose.yml',encoding='utf-8')); print('yaml ok')"
docker compose config    # 需在有 Docker 的环境执行
```

### TASK-002 → Review

**完成了什么**

- `apps/api/pyproject.toml`：`requires-python = ">=3.12"`；依赖 `fastapi`、`uvicorn[standard]`、`pydantic-settings`、`sqlalchemy[asyncio]`、`aiosqlite`、`psycopg[binary]`；`dev` 依赖 `pytest`、`httpx`。
- `app/core/config.py`：`Settings`（pydantic-settings，读环境变量与 `.env`），提供 `async_database_url` / `sync_database_url` / `db_dialect`，自动把 `sqlite://` 映射为 `sqlite+aiosqlite://`、`postgresql://` 映射为 `postgresql+psycopg://`。
- `app/core/db.py`：SQLAlchemy 2.0 异步引擎（惰性创建、URL 变化自动重建）、`check_database()`（`SELECT 1`，失败捕获降级）、SQLite 父目录自动创建、`dispose_engine()`。
- `app/core/exceptions.py`：统一错误响应 `{"error": {"code", "message", "details"}}`，覆盖 `AppError`、`HTTPException`、`RequestValidationError`、未捕获异常。
- `app/api/v1/health.py`：`GET /api/v1/health` → `{status, db_connected, db_dialect, version}`，`status` 为 `ok` / `degraded`。
- `app/main.py`：`create_app()` 工厂、CORS（默认 `http://localhost:5173`）、lifespan（启动准备、关闭 dispose）、根路径导航 JSON。
- `tests/`：4 个用例（健康 ok、数据库不可达降级、`/openapi.json` 与 `/docs`、404 统一错误格式）。
- `apps/api/Dockerfile` 替换为真实镜像（`python:3.12-slim` + uvicorn），新增 `apps/api/.dockerignore`。

**未覆盖 / 边界**

- 本机测试运行在 Python 3.13.14（`winget` 安装的 3.12 未落到可用路径，`py -3.12` 不可用）；代码未使用 3.13 专属语法，`requires-python = ">=3.12"`，容器镜像固定 `python:3.12-slim`。
- 本机无 Docker / PostgreSQL，未连真实 PostgreSQL 验证；`postgresql+psycopg` URL 映射只做了代码级检查，SQLite 分支有测试覆盖。
- 鉴权、Alembic 迁移、业务模型不在本任务范围（TASK-004 / TASK-018）。

**如何验证**

```bash
cd apps/api
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest          # 4 passed
.venv/Scripts/python -m uvicorn app.main:app --port 8000
# curl http://127.0.0.1:8000/api/v1/health
#  → {"status":"ok","db_connected":true,"db_dialect":"sqlite","version":"0.1.0"}
# curl -I http://127.0.0.1:8000/docs      → 200
# curl -I http://127.0.0.1:8000/openapi.json → 200
```

### TASK-003 → Review

**完成了什么**

- `apps/web/` 初始化：React 19.3 + TypeScript 5.7 + Vite 6.4 + Tailwind CSS 4（`@tailwindcss/vite`）+ shadcn/ui 配置（`components.json`、`src/lib/utils.ts`、`src/components/ui/button.tsx`）+ TanStack Query 5 + Zustand 5 + lucide-react。
- OpenAPI 类型链路：`npm run gen:api` 用 `openapi-typescript` 从运行中的后端 `http://localhost:8000/openapi.json` 生成 `src/api/schema.d.ts`；`src/api/client.ts` 的 `HealthResponse` 直接推导自生成类型的 `paths["/api/v1/health"]["get"]["responses"]["200"]`，无手写重复类型。
- 首页 `src/App.tsx`：TanStack Query `useHealth` 轮询 `GET /api/v1/health`（15s + 窗口聚焦刷新），展示 `status` / `db_connected` / `db_dialect` / `version`；含加载态、错误重试、`degraded` 降级态与「查看原始响应」（Zustand 管理）。
- `ErrorBoundary` 兜底；请求默认走同源相对路径：开发/预览由 Vite 代理 `/api → 127.0.0.1:8000`，生产由 `nginx.conf` 反代 `api:8000`。
- `apps/web/Dockerfile` 替换为多阶段构建（`node:22-alpine` 构建 → `nginx:1.27-alpine` 托管），新增 `nginx.conf`、`.dockerignore`；提交 `package-lock.json` 供 `npm ci`。

**未覆盖 / 边界**

- 未添加前端单测（Vitest / Playwright 不在本任务验收范围）。
- 仅用 Vite preview + 无头 Edge 验证渲染，未做人工交互操作。
- shadcn/ui 目前只落了 `Button` 组件与配置，其余组件按后续任务用 `npx shadcn add` 补齐。
- 分支已 rebase 到最新 main 并切 base 为 `main`（原 `88efb7b` → `1b4263e`，树内容一致，PR 现为 TASK-003 独立 26 文件 diff）。
- 复审必改项（`apps/web/Dockerfile` 最终阶段保留 `COPY . /usr/share/nginx/html`）：当前 head 已确认最终阶段仅 `COPY nginx.conf` + `COPY --from=build /app/dist /usr/share/nginx/html`，无整目录 COPY；并补注释防回归。

**如何验证**

```bash
cd apps/api && .venv/Scripts/python -m uvicorn app.main:app --port 8000   # 先起后端
cd apps/web && npm ci && npm run gen:api && npm run build                # 零 TS 错误
npm run preview    # http://localhost:4173 → 服务正常 / sqlite / 0.1.0
```

### TASK-004 → Review

**完成了什么**

- ORM 模型（`apps/api/app/models/`，SQLAlchemy 2.0 声明式）：`base.py`（命名约定、`Uuid` 主键、`JSONType`=PostgreSQL JSONB / SQLite JSON、时间戳 Mixin）、`enums.py`（全部枚举用 `native_enum=False` 的 VARCHAR + CHECK，避免原生 ENUM）、`meta.py`、`instance.py`、`governance.py`、`auth.py`，统一由 `__init__.py` 导出 `Base`。
- 共 21 张表：`workspaces`；`meta_obj_types`、`meta_item_types`、`meta_part_types`、`meta_attribute_types`、`meta_type_attributes`、`role_mappings`；`libraries`、`items`、`parts`；`issues`、`issue_refs`、`view_configs`、`consistency_runs`、`consistency_findings`、`audit_logs`、`import_jobs`；`users`、`groups`、`group_members`、`library_acls`（表先建好，TASK-018 启用认证与 ACL）。
- 关键约束与索引：
  - `items`：`lineage_id`、`version_num`、`status`、`is_frozen`、`desc_format`、`desc_plain` 等全部就位；`UNIQUE(workspace_id, external_xid)`、`UNIQUE(lineage_id, version_num)`、同一 lineage 仅允许一个 `is_latest` 的部分唯一索引 `uq_items_lineage_latest`（SQLite `WHERE is_latest = 1` / PostgreSQL `WHERE is_latest`）；复合索引 `(workspace_id, item_type_sid)`、`(workspace_id, lineage_id)`、`(workspace_id, name)`、`(workspace_id, is_latest)`；PostgreSQL 另有 `attributes` 的 `GIN(jsonb_path_ops)` 索引（模型侧 `ddl_if(dialect="postgresql")`，迁移里按方言守卫）。
  - `parts`：`(workspace_id, owner_item_id, part_type_sid)` 下行展开、`(workspace_id, def_item_id, part_type_sid)` 上行反查、`(workspace_id, part_type_sid)` 及 PostgreSQL `attributes` GIN；`UNIQUE(workspace_id, external_xid)`（可空）。
  - 元模型按 `(workspace_id, sid)` 唯一；`items.item_type_sid`、`parts.part_type_sid`、`meta_part_types.*`、`meta_type_attributes.attribute_type_sid` 均为同 workspace 的复合外键，杜绝跨 workspace 串引用。
- Alembic：`apps/api/alembic.ini` + `app/migrations/{env.py,script.py.mako,versions/0001_initial_schema.py}`；URL 由 `Settings.sync_database_url` 解析（`DATABASE_URL` 可覆盖），`render_as_batch` 支持 SQLite 后续变更；`pyproject.toml` 新增 `alembic>=1.13`。
- 测试 `tests/test_migrations.py`（5 例）：空 SQLite `upgrade head` / `downgrade base` 往返；迁移结果与 ORM metadata 表/列逐一比对；核心复合索引存在性；`is_latest` 部分唯一索引拒绝同 lineage 双 latest；离线 PostgreSQL DDL 编译（JSONB / `DEFAULT true|false` / GIN / 部分索引 / 复合外键 / 降级 DROP）。

**未覆盖 / 边界**

- 本机无 Docker / PostgreSQL：**未在真实 PostgreSQL 上执行 upgrade/downgrade**，仅用 `alembic ... --sql` 离线编译校验 DDL 合法；需在有 PG 的环境补跑 `alembic upgrade head && alembic downgrade base`。
- `parts.def_item_id` 设计为可空 + `ON DELETE SET NULL`：导入快照里目标缺失的悬空边保留为 NULL，交由一致性检查引擎（TASK-011）报告，不用数据库外键直接拒收。
- `meta_item_types.default_view_id` 仅存 UUID 不加 DB 外键，避免与 `view_configs` 形成循环依赖；`consistency_findings` / `audit_logs` / `library_acls` 的多态目标列（`target_id`、`principal_id`）同样不设外键。
- 名称模糊检索的 PostgreSQL `pg_trgm` 扩展与 GIN 文本索引未纳入本任务（可用 `CREATE EXTENSION` 受权限限制），当前为 `(workspace_id, name)` B-Tree；模糊匹配留待查询任务决定。
- `users` / `groups` / `library_acls` 只建表与约束，登录、JWT、ACL 判定在 TASK-018。

**如何验证**

```bash
cd apps/api
alembic upgrade head          # 空库建 21 张表，alembic_version = 0001_initial_schema
alembic downgrade base        # 回到空库
alembic upgrade head --sql > /tmp/pg.sql   # 配 DATABASE_URL=postgresql... 可离线检查 PG DDL
.venv/Scripts/python -m pytest            # 9 passed（4 health + 5 migrations）
```
