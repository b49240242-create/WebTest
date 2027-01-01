# 任务状态看板

> 维护规则见 `docs/conventions.md` §3：开工前改 `In Progress`，提交推送后改 `Review` 并附说明，审查通过后改 `Done`。
> 状态枚举：`Todo` / `In Progress` / `Review` / `Done` / `Blocked`。

## 总览

| 编号 | 任务 | 依赖 | 分支 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- |
| TASK-001 | Monorepo 骨架、`.gitignore` 与 Docker Compose | - | `feat/task-001-skeleton` | Done | PR #1，merge `996c7bb` |
| TASK-002 | 后端 FastAPI 基础框架、配置与健康检查 | TASK-001 | `feat/task-002-fastapi` | Done | PR #2，squash 合并 main `739dea7` |
| TASK-003 | 前端 Vite + React + TS + OpenAPI 类型链路 | TASK-001, 002 | `feat/task-003-web` | Done | PR #3，squash 合并 main `f841490` |
| TASK-004 | 核心数据库 Schema 与 Alembic 初始迁移 | TASK-002 | `feat/task-004-schema` | Done | PR #4，squash 合并 main `f0a4079`（含 `sort_order` 默认值修复） |
| TASK-005 | 脱敏合成测试夹具生成脚本（`synthetic_demo`） | TASK-004 | `feat/task-005-synthetic-fixtures` | Done | PR #5，squash 合并 main `ab617be` |
| TASK-006 | SQLite 快照只读导入器与 Schema 探测 | TASK-004, 005 | `feat/task-006-sqlite-importer` | Done | PR #6，squash 合并 main `af45058` |
| TASK-007 | ModelExchange XML 流式导入器（含 RVF 告警标记） | TASK-004, 005 | `feat/task-007-xml-importer` | Done | PR #7，squash 合并 main `d4c5ba0` |
| TASK-008 | Workspace / 元模型 / 角色映射 API | TASK-004 | `feat/task-008-meta-workspace-api` | Review | Workspace 列表/详情/删除 + 元模型 summary/dictionary/类型字典 + 角色映射 GET/PUT/JSON 上传；pytest 43 passed |
| TASK-009 | Item / 树懒加载 / 反向引用 / 模糊搜索 API | TASK-004, 008 | `feat/task-009-014-batch` | Review | items 搜索/详情/children/references API；含 PR #8 两条复审建议修复 |
| TASK-010 | 多跳追溯与路径查询引擎（递归 CTE + 防环） | TASK-009 | `feat/task-009-014-batch` | Review | trace（递归 CTE 防环）+ path（BFS）；白/黑名单、max_depth 上限 12、max_nodes 截断 |
| TASK-011 | 一致性检查引擎与预置规则包 | TASK-008, 009 | `feat/task-009-014-batch` | Review | 6 条预置规则，结果持久化 consistency_runs/findings；注入缺陷逐规则检出 |
| TASK-012 | 前端三栏工作台壳体、ErrorBoundary 与路由 | TASK-003 | `feat/task-009-014-batch` | Review | TopBar（Workspace 切换/Ctrl+K/导入）+ 可拖拽三栏 + ErrorBoundary/Loading/Empty |
| TASK-013 | Overview 仪表盘与异步导入弹窗（SSE 进度） | TASK-006, 007, 012 | `feat/task-009-014-batch` | Review | 指标卡 + 分布图；mode=async 导入 + SSE 进度端点 + ImportModal 告警/RVF 展示 |
| TASK-014 | 虚拟化结构树、动态属性面板与 RVF 提示 | TASK-009, 012 | `feat/task-009-014-batch` | Review | TanStack Virtual 懒加载树；动态属性面板；rvf_binary 明确提示 |
| TASK-015 | Configurable Grid 矩阵视图与 Excel 导出 | TASK-009, 012 | `feat/task-015-grid-export` | Done | TanStack Table 可配置列矩阵 + `POST /workspaces/{wid}/export/excel`（样式表头/自动筛选/Metadata 工作表）+ 视图配置 CRUD；pytest 65 passed；已合并 PR #10 |
| TASK-016 | 端到端追溯图谱画布（React Flow + ELKjs） | TASK-010, 012 | `feat/task-016-trace-graph` | Done | React Flow v13 + ELK Layered 分层布局；类型色标/PartType 过滤/点击高亮上下游/缩放+小地图/Inspector 联动/截断提示条；npm build 通过；已合并 PR #11 |
| TASK-017 | SOA 与网络拓扑全链路视图 + 联动定位 | TASK-010, 014, 016 | `feat/task-017-topology-soa` | Done | 角色驱动 Topology & SOA 双视角（复用 GraphCanvas）；未配置角色引导面板；Checks 发现项一键跳转高亮；无写死 SID；npm build 通过；已合并 PR #12 |
| TASK-018 | 认证/Library ACL、版本化编辑发布与审计日志 | TASK-009, 014 | `feat/task-018-auth-acl-versioning` | Done | JWT 认证 + Library ACL + 草稿/编辑/Release 冻结（409 next_action）/新版本 + audit_logs JSON Diff + 前端登录/编辑/历史 Diff 抽屉；pytest 64 passed；npm build 通过；已合并 PR #13 |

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

### TASK-004 → Done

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
.venv/Scripts/python -m pytest            # 10 passed（4 health + 6 migrations，含 PG 方言整数默认值回归）
```

**合并记录**

- 复审必改项已修复（`ad4d858`）：`MetaTypeAttribute.sort_order` 的 `server_default` 由 `false()` 改为 `text("0")`，与 `0001_initial_schema.py` 对齐；新增 `test_model_integer_defaults_compile_for_postgresql` 回归用例；`pytest` 10 passed。
- PR #4 已 Squash and merge 至 `main`（`f0a4079`），分支已删除。

### TASK-005 → Done

**完成了什么**

- 新增 `fixtures/synthetic_demo/generate_synthetic_demo.py`（仅标准库、确定性生成）：一次产出 `model_exchange_demo.xml`、`roles.json`、`manifest.json` 与本地 `synthetic_demo.sqlite`（`*.sqlite` 被 `.gitignore` 忽略，按需生成）。
- 合成数据规模：10 ObjType / 10 ItemType / 8 PartType / 5 AttributeType / 8 条类型-属性绑定 / 10 条角色映射 / 2 个 Library；**48 个 Item**（HARA 4 → SG 6 → FSC 6 → FSR 10 → ECU 4；SVC 3 → IFC 4 → EP 5 → VLAN 3 → CTRL 3）；**49 条 Part**，边两端类型与 PartType 定义在脚本内断言匹配。
- RVF 样例：`xid-sg-005`、`xid-ep-004` 两个 Item 的 `<Description>` 仅有 `<Binary encoding="base64">` 而无 `<Plain>`；SQLite 快照中 `desc_format='rvf_binary'`、`desc_plain IS NULL`、`desc_raw_ref='rvf/<external_xid>.rvf.b64'`，其余 46 个为 `plain`。
- `model_exchange_demo.xml`：`<Info>`（含 `ExportConfig` 四项开关与 `ExportDate`）、`<Meta>`（`ObjTypes`/`ItemTypes`/`PartTypes`/`AttributeTypes` 含枚举值）、`<Items>`（属性、描述、内嵌 `<Parts>`）；`ObjType` 与 `ItemType` 共用 SID 集合，`PartType.defObjTypeSid` 直接指向目标 Item 类型。
- `roles.json`：`profile=synthetic_demo` + 10 个逻辑角色（`HARA_Event`、`SafetyGoal`、…、`Controller`）；`manifest.json` 记录计数、各类型 Item/Part 数量、`rvf_binary_only_xids`、两条链路定义与文件清单。
- 去标识化：所有名称/描述/IP 均为虚构；脚本内置哈希化敏感词守卫（生成前扫描全部文本，命中即抛错中止，黑名单仅存 SHA-256，不在公开仓重复旧词）。
- `synthetic_demo.sqlite` 列集合与 ORM 10 张业务表（`workspaces`、`meta_*`、`role_mappings`、`libraries`、`items`、`parts`）逐一一致，外键校验为空；`conftest.py` 新增 session 级 `synthetic_demo_dir` 夹具供 TASK-006/007/010/011 测试直接复用。
- 测试 `tests/test_synthetic_fixtures.py`（4 例）：两次生成字节一致且与仓库已提交的 XML/JSON 产物一致；XML 结构/计数/RVF 精确为 2 条；PartType 与两端类型匹配；SQLite 列集合=ORM、计数与 manifest 一致、RVF 行为、角色目标存在、两条链路可端到端到达且涵盖 2 个 RVF 节点。

**未覆盖 / 边界**

- `synthetic_demo.sqlite` 不入库（遵循 `*.sqlite` 忽略红线），使用方需先运行生成脚本或请求 `synthetic_demo_dir` 夹具。
- 快照只包含 10 张核心业务表，不含 `issues`/`view_configs`/`users` 等治理与权限表；治理表由导入器或应用侧自行初始化。
- 所有 Item 均为 `version_num=1 / Released / is_latest`，未构造历史版本与草稿态；多版本场景留待追溯/版本任务另造数据。
- 除 2 条 RVF 外未刻意埋入一致性错误（悬空边、VLAN 冲突等），规则测试可在用例里按需改写夹具副本。

**如何验证**

```bash
python fixtures/synthetic_demo/generate_synthetic_demo.py   # 生成 xml / roles / manifest / sqlite
cd apps/api
.venv/Scripts/python -m pytest tests/test_synthetic_fixtures.py -q   # 4 passed
.venv/Scripts/python -m pytest -q                                    # 14 passed（4 health + 6 migrations + 4 fixtures）
```

**合并记录**

- PR #5 已 Squash and merge 至 `main`（`ab617be`），分支已删除。

### TASK-006 → Done

**完成了什么**

- `apps/api/app/services/importer/sqlite_importer.py`：
  - 只读打开：`file://...?mode=ro` URI + `PRAGMA query_only=ON`，写入只读连接直接报错；校验 `.sqlite/.sqlite3/.db` 扩展名与 SQLite 文件头。
  - `probe_sqlite_snapshot()` 自动探测：表清单、列顺序、行数、外键（`PRAGMA foreign_key_list`）、文件大小/页结构、SHA-256（流式读取）与总行数。
  - `SnapshotAdapter` 可配置映射：默认同名表/列，支持 JSON 覆盖 `tables`（逻辑表→源表）与 `columns`（逻辑表→{逻辑列→源列}），带配置校验与指纹（SHA-256）。
  - 导入：`workspaces/meta_*/role_mappings/libraries/items/parts` 按外键拓扑顺序写入；批量 `chunk_size=1000`（可传参）；每批提交并更新 `import_jobs.progress`（上限 99，完成置 100）与 `stats_json`。
  - 主键重映射：所有目标主键用 `uuid5(workspace_id, 逻辑表:源键)` 重新生成（与源库 ID 隔离，多 workspace 不冲突）；现有 `external_xid`、`lineage_id` 分组、属性 JSON 均保留；`meta_item_types.parent_sid` 与 `libraries.parent_id` 自引用外键先插入后统一回填（支持父子乱序）。
  - 悬空边：`parts.owner_item_id` 缺失 → 跳过并计数；`def_item_id` 为空/缺失 → 保留边但置 NULL；摘要返回 `dangling_edge_count` 与最多 20 条样例（含 reason）。
  - RVF 保护：`desc_format='rvf_binary'` 且 `desc_plain` 为空/空白时归一为 `NULL` 并计入告警，不会出现空字符串冒充已解析。
  - 幂等：源文件 SHA-256 + Adapter 指纹相同 → 不重复写入，复用已有 workspace，记录一条 succeeded 的 import job，并返回 `idempotent=true` 与 `idempotent_hint`。
  - 失败清理：导入中途异常会回滚并删除已创建 workspace（级联清理子表），再单独记录一条 `failed` 的 import job（`workspace_id=NULL`、`error_message`、已处理进度），错误 details 带 `job_id`。
- 路由 `POST /api/v1/workspaces/import/sqlite`（`app/api/v1/workspaces.py`）：multipart `file` + 可选 `adapter`（JSON 字符串）+ 可选 `workspace_name`；流式落盘到 `DATA_DIR/uploads/` 并限制 `MAX_UPLOAD_MB`（超限 413），非法扩展名 400、空文件 400、损坏文件 400、Adapter 配置错误 400、缺失表/列 400；新导入返回 201、幂等命中返回 200。校验失败的临时文件会删除，成功后保留在 uploads。
- 响应模型 `app/schemas/imports.py`：`ImportSummary`（`job_id`、`workspace_id`、`sha256`、`idempotent`/`idempotent_hint`、`table_counts`、`unmapped_columns`、`unmapped_tables`、`dangling_edge_count`、`dangling_edge_samples`、`warnings`、`duration_ms`、`probe` 全量 Schema 探测）。
- 依赖：`pyproject.toml` 新增 `python-multipart>=0.0.9`（FastAPI 表单上传必需）；新增 `services/__init__.py`、`services/importer/__init__.py`。
- 测试 `tests/test_sqlite_importer.py`（13 例）：Schema 探测（表/列/行数/外键/哈希）；只读连接拒绝写入；合成夹具端到端导入（48 items / 49 parts / RVF 2 条 desc_plain NULL / 外键检查 / HARA→ECU 四跳可达 / import_jobs succeeded 100）；重复导入 200+幂等提示且不重复写入；非法扩展名/空文件/损坏文件拦截；缺表拦截；自定义 Adapter + 未映射列/未映射表 + 两类悬空边 + 父子类型乱序；非法 Adapter JSON；chunk=5 多批进度回调单调递增与 job 最终 100；库父子外键重映射；`MAX_UPLOAD_MB` 超限 413。`conftest.py` 新增 `migrated_client`（先 Alembic upgrade 再起 TestClient）。

**未覆盖 / 边界**

- 仅支持单 workspace 快照：源 `workspaces` 多于 1 行或各表 `workspace_id` 去重后多于 1 个时返回 `multiple_workspaces_unsupported`。
- 快照中的 `users/groups/audit_logs/issues/view_configs/consistency_*` 不在导入范围；`items.owner_user_id/created_by` 置 NULL。
- 未在真实 PostgreSQL 上跑导入（本机无 PG），目标库写入全部经 SQLAlchemy Core，理论兼容 PG；时间戳用 DB 默认值。
- 悬空边样例最多保留 20 条，全量计数保留在 `dangling_edge_count`；告警字符串仅英文。
- 大文件内存：源表按 chunk 流式读取，但 `items` 源 ID 集合与 `item_ext_by_source_id` 映射常驻内存（用于 parts 校验），百万级 item 的内存占用未压测。
- 未新增前端类型/页面（OpenAPI 已包含新端点，`apps/web` 的 `schema.d.ts` 待 TASK-013 联调时重新生成）。

**如何验证**

```bash
cd apps/api
.venv/Scripts/python -m pytest tests/test_sqlite_importer.py -q   # 13 passed
.venv/Scripts/python -m pytest -q                                 # 27 passed
# 手工验证（先启动后端并确保已 alembic upgrade head）：
# curl -F "file=@../../fixtures/synthetic_demo/synthetic_demo.sqlite" \
#      http://127.0.0.1:8000/api/v1/workspaces/import/sqlite
```

**合并记录**

- PR #6 已 Squash and merge 至 `main`（`af45058`），分支已删除。

### TASK-007 → Done

**完成了什么**

- `apps/api/app/services/importer/sw_xml_importer.py`（文件名按 `tasks/tasks.md` 规格）：
  - 使用 `lxml.etree.iterparse`（`start`/`end` 事件 + `huge_tree=True`）流式解析 `<ModelExchange>`；每个 `<Item>` 及元模型子元素处理完即 `clear()` 并删除前驱兄弟，避免整树驻留内存；禁用实体解析 / 外部 DTD / 网络访问（防 XXE）。
  - 解析 `<Info>`（`Name`、`ExportDate`、`ExportConfig` 及 `ExportedItem` 等任意子元素原样保留）、`<Meta>`（`ObjTypes`/`ItemTypes`/`PartTypes`/`AttributeTypes`，以及可选的 `TypeAttributes`、`Libraries` 与命名空间前缀）、`<Items>`（`Description`/`Attributes`/`Parts`）。
  - 原始元数据写入 `workspaces.metadata_json.modelExchange`：`version`/`generator`/`rootAttributes`/`info`（含 ExportConfig 原样键值）/`exportConfig`/`exportDate`/`exportedItem`。
  - **RVF 严格区分**：`<Description>` 有非空 `<Plain>` → `desc_format='plain'`；仅 `<Binary>`（或无可用 `<Plain>` 的空白 `<Plain>` + `<Binary>`）→ `desc_format='rvf_binary'`、`desc_plain=NULL`（绝无空字符串冒充），原始 base64 负载落盘到 `DATA_DIR/rvf/<workspace_id>/<xid>.rvf.b64` 并写 `desc_raw_ref='rvf/<workspace_id>/<xid>.rvf.b64'`；同时含 Plain 与 Binary → 以 Plain 为准并保留二进制引用（`mixed_description_count`）；`<Plain>` 为空且无 Binary → `desc_format='none'` 并告警。
  - RVF 告警：聚合告警明确给出数量与 `external_xid` 清单（如合成夹具 2 条：`xid-sg-005, xid-ep-004`），并写入 `import_jobs.warnings_json`；非法 base64 另计告警且不阻断导入（`base64_valid=false` 留在明细中）。
  - 元模型校验：重复 `ObjType/ItemType/PartType/AttributeType` sid → 400 `duplicate_meta_sid`；`PartType` 引用未知 `ownerTypeSid`/`defObjTypeSid` → 400 `unknown_part_type_reference`；`ItemType.parentSid` 未知 → 置 NULL + 告警；未知 `dataType` → 回退 `string` + 告警。
  - 属性解析：按 `AttributeTypes` 的 `dataType` 转换（`int`/`float`/`bool`/`string`/...），`enum_values` 收集 `<EnumValues>/<EnumValue>`，`defaultValue` 按声明类型转换；多值属性支持 JSON 数组或重复 `<Attribute>` 合并；未知属性 sid / 转换失败保留原值并计告警。
  - 实例写入：`chunk_size=1000` 分批，每批提交并更新 `import_jobs.progress`（按读取字节估算、单调递增，上限 99，完成置 100）与 `stats_json`；`libraries` 若无显式定义则按 Item 的 `library` key 自动创建占位库（计入 `libraries_auto_created`），显式 `<Library>` 支持父级关系回填。
  - 关系边：稳定 UUID（`uuid5(workspace_id, kind:key)`）；`defXid` 前向引用先插 NULL、目标出现后在刷新时批量回填（自引用/后向引用直接解析）；缺目标（永不出现）或缺失 `defXid` 记为悬空边，`def_item_id` 保持 NULL 并给出最多 20 条样例；`PartType.ownerTypeSid` 与所属 Item 类型不一致计告警。
  - 幂等：XML 文件 SHA-256 相同 → 不重复写入，复用已有 workspace 并返回 `idempotent=true` 与 `idempotent_hint`（新建一条 succeeded 的 import job）。
  - 失败清理：解析/校验/写入失败 → 回滚并级联删除已创建 workspace、清理该 workspace 的 RVF 落盘目录，另记一条 `failed` import job（`workspace_id=NULL`、`error_message`、已处理进度/计数），错误 details 带 `job_id`。
- 路由 `POST /api/v1/workspaces/import/xml`（`app/api/v1/workspaces.py`）：multipart `file`（仅 `.xml`）+ 可选 `workspace_name`；流式落盘 `DATA_DIR/uploads/` 并受 `MAX_UPLOAD_MB` 限制；新导入 201，幂等命中 200；校验失败上传文件删除。
- 响应模型（`app/schemas/imports.py`）：`XmlImportSummary`（`job_id`、`workspace_id`、`sha256`、`idempotent*`、`model_exchange_version`、`generator`、`export_date`、`export_config`、`table_counts`、`rvf_binary_count`、`rvf_binary_items`（`external_xid`/`desc_raw_ref`/`payload_bytes`/`payload_sha256`/`base64_valid`）、`mixed_description_count`、`libraries_auto_created`、`dangling_edge_count`、`dangling_edge_samples`、`warnings`、`duration_ms`）。
- 依赖：`pyproject.toml` 新增 `lxml>=5.2`。
- 测试 `tests/test_xml_importer.py`（9 例）：
  1. 合成 XML 经 HTTP 端到端导入：ExportConfig/ExportDate/generator/元模型计数（10/10/8/5/0）、2 libraries、48 items、49 parts；**RVF 恰好 2 条 `xid-sg-005`/`xid-ep-004`**，DB 中 `desc_format='rvf_binary'` 且 `desc_plain IS NULL`、全库无 `desc_plain=''`、告警文本含数量与 xid、原始负载文件内容与 XML 一致；属性转换、HARA→ECU 递归 CTE 可达、外键/完整性检查、job succeeded/100、workspace metadata 保留。
  2. 重复上传同文件：第二次 200 + `idempotent=true`，workspace 复用，数据不翻倍，仅 2 个 RVF 文件。
  3. Description 规则矩阵 7 种：Binary-only、Plain、Plain+Binary 混合、空 Description、空白 Plain、空 Plain+Binary、非法 base64 → 3 条 RVF、告警与落盘文件精确。
  4. 前向/后向/自引用边 + 缺失 defXid + 不存在目标：`chunk_size=1` 下回填正确，悬空边 2 条、样例 reason 精确。
  5. `chunk_size=4` 流式 25 Item/24 Part：进度回调单调且 ≤99，全部边解析。
  6. 默认命名空间 XML、显式/自动 Library、TypeAttributes 绑定、int/enum/multivalue/unknown 属性转换与告警。
  7. 错误拦截：非法扩展名/空文件/畸形 XML/错误根节点/Items 早于 Meta/未知 ItemType/未知 PartType/重复 Item xid/PartType 引用未知 owner/重复元模型 sid；失败后 workspace=0、failed job 8 条且 `workspace_id IS NULL`。
  8. 流中途失败（未知 PartType）：workspace/items/parts/libraries 全部清理，RVF 落盘目录清理，仅留 1 条 failed job。
  9. 未知 parentSid、未知 status、非法 sortOrder 的告警与回退值。

**未覆盖 / 边界**

- 真实大文件（30MB~500MB）未做内存/耗时压测；流式清理策略已实现，但 `xids` 映射与 `pending_by_target` 常驻内存（每条 Item 一个字符串键），百万级 Item 的内存占用待实测。
- `import_jobs.progress` 按已读取字节比例估算（lxml 有预读缓冲），适合进度展示，不作为精确比例。
- XML 中缺少显式 `<Libraries>` 时，Item 的 `library` key 会生成占位 Library（`name=key`），不会还原原库显示名。
- 多值属性值仅识别 JSON 数组字符串或重复 `<Attribute>`；`<Binary>` 负载原样保存 base64 文本，未做解码后的业务解析（符合“不冒充已解析”原则）。
- 未在真实 PostgreSQL 上执行（本机无 PG）；写入全部经 SQLAlchemy Core，理论兼容。
- 未更新前端 `schema.d.ts`（待 TASK-013 联调时重生成）；未实现 SSE 进度端点（TASK-013）。

**如何验证**

```bash
cd apps/api
.venv/Scripts/python -m pytest tests/test_xml_importer.py -q   # 9 passed
.venv/Scripts/python -m pytest -q -o addopts=""                # 36 passed
# 手工验证（先启动后端并确保已 alembic upgrade head）：
# curl -F "file=@../../fixtures/synthetic_demo/model_exchange_demo.xml" \\
#      http://127.0.0.1:8000/api/v1/workspaces/import/xml
```

**合并记录**

- PR #7 已 Squash and merge 至 `main`（`d4c5ba0`），分支已删除。
- 附：按 PR #7 复审的两条非阻塞建议做了硬化（随 TASK-008 PR 提交）：`_safe_filename_component()` 在发生字符替换时也追加原值短哈希（防 `a/b` 与 `a_b` 撞名），并在 RVF 落盘前用 `resolve()` + `parent == base_dir` 做路径纵深防御；新增 `test_rvf_filename_component_collision_defense`（XML 导入测试 10 passed）。

### TASK-008 → Review

**完成了什么**

- `apps/api/app/api/v1/workspaces.py`（新增 3 个端点）：
  - `GET /api/v1/workspaces`：`limit`（1..200，默认 50）/`offset`/`source_type` 过滤；返回 `{items, total, limit, offset}`；每项含 `id/name/source_type/schema_version/created_at/counts`（items/parts/libraries/item_types/part_types/attribute_types/role_mappings/import_jobs 计数）。
  - `GET /api/v1/workspaces/{id}`：在列表项基础上增加 `metadata_json`（导入保留的 ExportConfig/ExportDate/modelExchange 等原始元数据）、`items_by_type` / `parts_by_type`（含 0 项，按 count 降序、sid 升序）、`desc_format_counts`（none/plain/html/rvf_binary）。
  - `DELETE /api/v1/workspaces/{id}`：显式按依赖顺序删除 20 张表（governance → auth 关联 → import_jobs → parts/items/libraries → meta_* → workspaces），不依赖 SQLite 是否开启外键级联；返回各表 `deleted_rows`；提交后安全清理 `DATA_DIR/rvf/<workspace_id>/`（`resolve()` + `is_relative_to` 防穿越）并返回 `rvf_files_removed`；不影响其他 workspace 与全局失败任务（`workspace_id IS NULL`）。
- `apps/api/app/api/v1/meta.py`（新增）：
  - `GET /workspaces/{wid}/meta/summary`：`meta_counts`（obj/item/part/attribute types、type_attributes、role_mappings）、`data_counts`（libraries/items/parts）、`desc_format_counts`、`items_by_type`、`parts_by_type`。
  - `GET /workspaces/{wid}/meta/dictionary`：一次返回 `item_types`（含绑定属性与枚举值）、`part_types`、`attribute_types`、`obj_types`、`role_mappings`、`enums`，前端零硬编码 SID 即可渲染树/表单/筛选器。
  - `GET /workspaces/{wid}/meta/item-types`、`/part-types`、`/attribute-types`、`/obj-types`、`/enums`（均返回 `{items,total}` 或枚举对象），以及全局 `GET /api/v1/meta/enums`。
  - `GET /workspaces/{wid}/meta/role-mappings`：返回 `{profile, description, roles[], warnings[]}`；每条角色解析 `target_exists/target_kind(item_type|part_type|obj_type)/target_name`。`profile/description` 存于 `workspaces.metadata_json.roleMappingProfile`（不覆盖导入元数据）。
  - `PUT /workspaces/{wid}/meta/role-mappings`：请求体与 `roles.json` 同构（`{profile?, description?, roles:[{logical_role,target_sid,description?}]}`），全量替换；校验 `logical_role` 非空/不重复（400 `duplicate_logical_role`）、`target_sid` 必须存在于当前 workspace 的 ItemType/PartType/ObjType（400 `unknown_target_sid`，details 列出 unknown）；事务失败不破坏原映射。
  - `POST /workspaces/{wid}/meta/role-mappings/import`：multipart 上传 `.json`（≤2MB，支持 UTF-8 BOM）；非法扩展名 400 `invalid_file_extension`、空/非 UTF-8/非法 JSON/非对象根 400 `invalid_role_mapping_json`、字段校验失败 400 `invalid_role_mapping_payload`、超限 413 `payload_too_large`；校验规则与 PUT 一致。
- `apps/api/app/core/db.py`：新增 `get_db_session()` FastAPI 依赖（每请求一个 AsyncSession）。
- `apps/api/app/schemas/meta.py`、`apps/api/app/schemas/workspaces.py`：全部响应/请求模型（`extra="forbid"`）。
- `apps/api/app/api/v1/router.py`：注册 `meta.global_router`、`meta.router`。
- 附：`sw_xml_importer.py` 两条 PR #7 复审建议硬化（见 TASK-007 合并记录）。
- 测试 `apps/api/tests/test_meta_workspace_api.py`（6 例）：列表/过滤/分页/详情/幂等/404；summary 与四类类型字典（ASIL 枚举值、默认值归一、绑定与 part 属性）；dictionary 与各独立端点一致性 + XML 导入 workspace（无 TypeAttributes/RoleMappings）字典仍完整；角色映射 GET/PUT/全量替换/重复与未知 SID/422 校验/失败不破坏数据/清空；roles.json 上传与 10 类非法输入；删除 workspace（含 issue/view/consistency/audit/acl/group 等治理行、RVF 落盘、全局失败任务与另一 workspace 均不受影响）；`test_xml_importer.py` 新增 1 例 → 10 例。

**接口语义约定**

- 所有元模型/角色映射端点均为 workspace 维度（路径带 `{workspace_id}`）；不存在的 workspace 统一返回 404 `workspace_not_found`（详情 `{workspace_id}`），非法 UUID 返回 422。
- `default_value`/`enum_values` 读取时会把历史导入中重复 JSON 编码的字符串标量还原（如 `"\"QM\""` → `"QM"`）。
- 属性绑定的 `sort_order` 升序；类型列表按 `sid` 升序；分布统计按 `count` 降序、`sid` 升序。
- 角色映射 `target_kind` 优先级：`item_type` > `part_type` > `obj_type`。

**未覆盖 / 边界**

- 未做认证/授权（TASK-018）、未提供 workspace 重命名（PATCH）与 import_jobs 列表/SSE 端点（TASK-013）。
- 未更新前端 `apps/web/src/api/schema.d.ts`（TASK-013 联调时用 `npm run gen:api` 重生成）。
- `role-mappings[].description` 在 PUT/import 中若传空串会原样存为空串（查询端按原值返回）。
- 未在真实 PostgreSQL 上执行（本机无 PG）；查询与删除全部经 SQLAlchemy Core/ORM。

**如何验证**

```bash
cd apps/api
.venv/Scripts/python -m pytest tests/test_meta_workspace_api.py -q   # 6 passed
.venv/Scripts/python -m pytest tests/test_xml_importer.py -q         # 10 passed
.venv/Scripts/python -m pytest -q -o addopts=""                      # 43 passed
# 手工验证（先启动后端并导入夹具）：
# curl http://127.0.0.1:8000/api/v1/workspaces
# curl http://127.0.0.1:8000/api/v1/workspaces/<wid>/meta/dictionary
# curl -X PUT -H "Content-Type: application/json" -d @../../fixtures/synthetic_demo/roles.json \
#      http://127.0.0.1:8000/api/v1/workspaces/<wid>/meta/role-mappings
```
### TASK-009 ~ 014 批次 → Review（统一评审）

分支 `feat/task-009-014-batch`（按用户要求六个任务一批完成后统一评审）。

**TASK-009（Item API）**

- `GET /api/v1/workspaces/{wid}/items`：`q` 对 name/external_xid 不区分大小写模糊匹配、`item_type_sid`/`status` 精确过滤、`limit`(1..200)/`offset` 分页，返回 `{items,total,has_more}`。
- `GET .../items/{id}`：详情 + 绑定属性定义（attribute_definitions）+ 上下游边分组计数。
- `GET .../items/{id}/children`：按 PartType 分组懒加载，每组独立分页与 `has_more`。
- `GET .../items/{id}/references`：Where Used 入边分页。
- 校验：非法 status / 未知 item_type_sid → 400；未知 workspace 404；跨 workspace 隔离。
- 顺手落实 PR #8 复审两条非阻塞建议：`_safe_filename_component` 改为与原始值 `cleaned == value` 比较（发生替换/首尾剥离即追加原值短哈希）；`_apply_role_mappings` 写事务外围补显式 `rollback()`。

**TASK-010（追溯引擎）**

- `POST /api/v1/query/trace`：递归 CTE 展开；防环：`depth < max_depth` 终止 + UNION 去重，比较全用原生 UUID 列（SQLite CHAR32 / PG UUID 行为一致），不做字符串拼接；方向 out/in/both；PartType 白/黑名单（expanding IN）；`max_depth` 默认 6 上限 12；超 `max_nodes` 按 depth 截断并 `truncated:true` + warning。
- `POST /api/v1/query/path`：按层 BFS 最短路径，visited 集合防环；方向语义严格（in 只沿 def→owner 展开）；`max_nodes` 访问上限。
- 测试覆盖：HARA→ECU 四跳可达、环路 A→B→A 不死循环且无重复节点、星型 60 子节点截断、白/黑名单交集、不可达方向、非法参数 422/400/404。

**TASK-011（一致性检查）**

- `services/checker/rules.py`：6 条声明式规则（dangling_edge / edge_type_mismatch / required_attribute_missing / enum_value_invalid / trace_chain_broken（chains 配置）/ topology_unbound（must_connect 配置））。
- `services/checker/engine.py`：执行 → findings 持久化到 `consistency_runs` / `consistency_findings`；单规则失败不阻断；整体失败落 FAILED run。
- API：`GET .../checks/rules`、`POST .../checks/run`、`GET .../checks/runs`、`GET .../checks/runs/{run_id}`（findings 分页）。
- 测试：干净夹具 0 findings；注入悬空边/类型不匹配/必填缺失/枚举非法四类缺陷逐规则检出；删除 FSR 出边触发 trace_chain_broken、删除 EP→VLAN 边触发 topology_unbound（验收标准场景）；未知规则 400、404、422。

**TASK-012（前端壳体）**

- `components/layout/TopBar.tsx`：品牌 + Overview/Explorer/Checks 导航 + Workspace 下拉切换（localStorage 持久化）+ Ctrl+K 搜索弹窗 + 导入按钮。
- `components/layout/SplitPanes.tsx`：可拖拽三栏（宽度 180–720px，右栏可折叠）。
- `components/SearchDialog.tsx`：模糊搜索 + 类型过滤 + 键盘导航，选中跳转 Explorer。
- `components/common/States.tsx`：Loading / Empty / ErrorPanel；`components/ErrorBoundary.tsx` 兜底整页异常。
- 路由：HashRouter，`/overview`、`/explorer`、`/checks`，未知路径回 overview。

**TASK-013（Overview + 异步导入）**

- 后端：`POST /workspaces/import/{sqlite|xml}` 新增 `mode=async` → 预创建 PENDING `import_jobs` 返回 202 `{job_id, events_url}`；后台线程执行导入，`progress_callback` 镜像进度到该 job，终态回写 summary / warnings / workspace_id。
- `GET /api/v1/import-jobs/{job_id}`（状态）与 `GET /api/v1/import-jobs/{job_id}/events`（SSE：progress → done/failed；前端另有轮询兜底）。
- 前端 `ImportModal`：类型选择 + 拖拽上传 + SSE 进度条（含当前写入表）+ 完成后表格计数 / RVF 告警 / 悬空边提示；完成自动刷新 workspace 列表与统计。
- `Overview`：Items / Parts / 类型定义 / 检查告警指标卡 + 类型分布条形图 + 描述格式分布 + 最近检查结果。

**TASK-014（结构树 + 动态属性）**

- `StructureTree`：TanStack Virtual 虚拟化；层级 ItemType → 对象（200/类型）→ 按 PartType 分组子节点（50/组），逐层懒加载、可无限下钻、折叠刷新。
- `ItemDetail`：按 `attribute_definitions` 动态渲染属性（必填标记、单位、枚举非法高亮、未设置提示、额外属性折叠区）；`desc_format=rvf_binary` 时显示明确琥珀色提示卡（说明二进制负载与原始引用），不显示空白误导。
- `Inspector`：Where Used + 分组子节点列表，点击联动切换详情。
- 前端构建（tsc + vite）通过；`schema.d.ts` 已用 `npm run gen:api` 重新生成。

**测试与验证**

```bash
cd apps/api && .venv/Scripts/python -m pytest -q -o addopts=""   # 58 passed
cd apps/web && npm run build                                     # tsc + vite 通过
```

测试分布：4 health + 6 migrations + 4 fixtures + 15 sqlite importer（含 2 async）+ 10 xml importer + 6 meta/workspace + 5 items + 4 query + 4 checks。

**未覆盖 / 边界**

- trace 的边集合为「与遍历同方向/同过滤条件」的边（自洽子图），跨层捷径边也会展示。
- SSE 为轮询 DB 的简化实现（0.4s 间隔，最长约 5 分钟）；生产可换 LISTEN/NOTIFY 或 Redis pub/sub。
- Explorer 左树每个类型最多列 200 个对象、每组子节点 50 个；更多请在详情页分页查看。
- 前端未写组件级单测（仓库未配置测试框架）；以 `npm run build`（tsc 严格检查）为验收门。
- 未在真实 PostgreSQL 上执行（本机无 PG）。

### TASK-015 → Review

**完成了什么**

- 后端 `app/api/v1/exports.py`：`POST /workspaces/{workspace_id}/export/excel`，请求体 `{q, item_type_sid, status, title, columns[], max_rows}`。列配置三种 kind：
  - `field`：白名单字段（external_xid / item_type_sid / name / version_label / version_num / status / is_latest / library_name / desc_format / updated_at），非法 key 422；
  - `attribute`：按 SID 取 item.attributes（item_type_sid 给定时校验绑定关系，未绑定 → 200 + Metadata 告警）；
  - `count`：outgoing_total / incoming_total（两次聚合查询，非 N+1）。
- 后端 `app/services/export/excel_exporter.py`：openpyxl 生成 .xlsx —— Sheet「Items」样式化表头（加粗/深底白字/边框/列宽自适应）、`auto_filter`（自动筛选）、冻结首行；Sheet「Metadata」来源元数据（title/workspace/时间戳/过滤条件/列清单/Row Count/Truncated/Warnings）。
- `app/api/v1/views.py`：视图配置 CRUD（复用既有 `view_configs` 表，无需迁移）——`GET/POST /workspaces/{wid}/views`（view_type 过滤 grid/graph/chart/check）、`DELETE /views/{view_id}`；config 上限 64KiB。
- items 列表接口新增 `include_counts=true`：一次返回字符串化 attributes + 出/入边计数（当前页两次聚合），Grid 矩阵免 N+1。
- 前端 `pages/GridView.tsx`（TanStack Table v8）：
  - 工具栏：ItemType / Status / 名称筛选 + 已保存视图加载 + 视图保存/删除 + 列显隐面板（含属性列，选中类型时来自元模型绑定属性）+ 导出按钮；
  - 表头点击排序（TanStack sorting）；`POST /export/excel` 下载 blob（解析 Content-Disposition 文件名）；
  - 路由 `/grid` + TopBar「Grid」导航。
- 依赖：后端 `openpyxl>=3.1`、前端 `@tanstack/react-table@^8`；`schema.d.ts` 已重新生成。

**验收对照**

- 导出的 .xlsx 包含表头样式（font.bold + fill 1F2937）、`auto_filter.ref`（如 `A1:F7`）与来源元数据工作表（Metadata）✓（test_export_api.py 逐项断言）。
- 空结果仍产出合法工作簿（仅表头 + Metadata Row Count=0）✓；截断（>max_rows）时 Metadata 写 Truncated=true + Warning ✓。

**测试与验证**

```bash
cd apps/api && .venv/Scripts/python -m pytest    # 65 passed（新增 5 export + 2 views）
cd apps/web && npm run build                     # tsc + vite 通过
```

测试分布：4 health + 6 migrations + 4 fixtures + 15 sqlite + 10 xml + 6 meta/workspace + 5 items + 4 query + 4 checks + 5 export + 2 views。

**未覆盖 / 边界**

- items 列表 include_counts 上限仍为 limit=200/页；导出上限 max_rows=5000（截断告警写入 Metadata）。
- Grid 未做服务端分页表格（一次取 200 行客户端排序）；更大数据量留待需要时升级。
- 属性列仅支持标量值（bool/str/int/float），复合 JSON 值 str() 展示。

### TASK-016 → Review

**完成了什么**

- `components/graph/elkLayout.ts`：ELK `layered` 自动布局封装（RIGHT 分层、88px 层间距、32px 节点间距、ORTHOGONAL 连线路由、自环边剔除防布局报错）；导出 `layoutGraph(nodes, edges, direction)`。
- `components/graph/TypeNode.tsx`：自定义节点（左色条 + 类型徽标 + 名称 + external_xid，选中描边/高亮外圈/淡化透明度），内置 Left(target)/Right(source) Handle。
- `components/graph/typeColors.ts`：16 色调色板；`assignTypeColors(sids)` 按工作区全量 ItemType 字典序分配**互不重复**颜色（修复初版哈希撞色：HARA 与 FSC 同紫）；`buildLegend()` 生成图例（类型名/颜色/数量）。
- `components/graph/highlight.ts`：`computeReachHighlight(clickedId, edges)` 纯函数 —— 沿边正向/反向 BFS，返回需高亮的上游+下游整条路径节点与边集合。
- `components/graph/GraphCanvas.tsx`：通用画布（可被 TASK-017 复用）——ELK 布局 + React Flow（`@xyflow/react` v13）渲染；支持 `highlightNodeIds/highlightEdgeIds`（路径边描蓝加粗、非路径节点/边淡化）、`selectedNodeId`、`typeColors`、`onNodeClick/onPaneClick`；`Controls`（缩放/自适应）+ `MiniMap`（按节点类型色着色）+ `Background` 点阵；布局未就绪显示「计算 ELK 分层布局…」。
- `pages/TraceGraph.tsx`：
  - 起点选择器：搜索（名称/External ID）下拉结果选择；支持 URL `?start=<itemId>` 直接定位（供 TASK-017 从检查报告跳转）；
  - 工具栏：方向（out/in/both）、最大跳数 1–12、节点上限（5–500，低值可触发截断验收）；
  - PartType 过滤 chips（来自 `meta-dictionary` 的 part_types，多选作白名单传给 trace 的 `edge_sids.include`）；
  - 截断提示条（`role="alert"` 琥珀色）：`truncated=true` 时显示于画布顶部，附后端 warnings；
  - 图例（实际出现的类型）；点击节点高亮上下游整条路径并联动右侧 Inspector（复用 `Inspector` 组件，其内点击上下游对象亦可反向高亮图中节点）；点击空白取消高亮；再次点击同节点取消；
  - 路由 `/trace` + TopBar「Trace」导航；`App.tsx` 改为 `React.lazy` 懒加载 Trace 页（elkjs 体积大，主包 438KB，图谱 chunk 独立加载）。
- 依赖：`@xyflow/react@^13`、`elkjs@^0.12`。

**验收对照**

- `truncated: true` → 画布顶部明显提示条 ✓（实测：HARA 起点 `max_nodes=5` 返回 `truncated=true` + warning「Graph expansion reached 11 nodes; truncated to the first 5 by depth.」）。
- 从 HARA 点击 → 高亮至对应 SG、FSC、FSR、ECU ✓（用真实 trace 响应 11 节点/12 边实测 `computeReachHighlight`：点击 HARA 高亮 11/11 节点、12/12 边，覆盖 HARA/SG/FSC/FSR/ECU 五类；点击 ECU 高亮其 6 个上游节点）。
- ELK 实测（真实 HARA trace 数据）：分层 x = 24:HARA | 320:SG×2 | 616:FSC×2 | 912:FSR×4 | 1208:ECU×2，无回边。

**测试与验证**

```bash
cd apps/web && npm run build     # tsc 严格 + vite 通过（TraceGraph 独立 chunk）
```

- 前端无单测框架：纯逻辑（布局/高亮/色标）用 `node --experimental-strip-types` 直接导入 TS 模块 + 真实 trace JSON 实测；模块可转换性经运行中 Vite dev server `200` 验证。

**未覆盖 / 边界**

- 布局为全量重算（trace 结果变化时），节点 >300 时 ELK 计算耗时上升；后端 `max_nodes` 上限 5000，前端默认 500。
- 边标签（PartType 名称）暂未显示在连线上（通过工具栏 chips 过滤）。
- 图谱无拖拽节点（ELK 布局为权威坐标）；可直接复用 `GraphCanvas` 接入 TASK-017。

### TASK-017 → Review

**完成了什么**

- 前端 `pages/TopologyView.tsx`（路由 `/topology`，`React.lazy` 懒加载，与 Trace 共用图谱 chunk）：角色驱动的两个专题视角，**无任何写死 SID**，全部通过当前 Workspace 的 `role_mappings`（`logical_role → target_sid`）解析：
  - 「服务定义 → 设计 → 部署」：阶段逻辑角色 `SOA_Service` / `SOA_Interface` / `SOA_Endpoint`；
  - 「Controller → Endpoint → VLAN → Connector」：阶段逻辑角色 `Controller` / `SOA_Endpoint` / `VLAN` / `Connector`。
- 数据装配：按阶段映射到的 ItemType 逐类 `GET /items?item_type_sid=`（每类 ≤200），再逐对象 `GET /items/{id}/children` 组装阶段间连线（只保留两端都在视图对象集合内的边）；带上限（250 对象）与截断告警。
- 复用 `components/graph/GraphCanvas`（ELK 布局/缩放/小地图）、`computeReachHighlight`（点击节点高亮上下游路径）、`assignTypeColors`/`buildLegend`，右侧 `Inspector` 联动。
- **未配置角色引导面板**：任一阶段角色未映射 / 映射目标不是有效 ItemType 时，不显示空白画布而展示引导面板 —— 视角所需的全部阶段角色与当前映射状态表、缺失角色说明、两种配置方式（`PUT /meta/role-mappings` 请求体示例 / `POST /meta/role-mappings/import` 上传 roles.json）；若部分阶段已配置，提供「仅查看已配置阶段」按钮降级查看。
- **Checks 联动定位**：`pages/Checks.tsx` 发现项表新增「定位」列 —— 对 `target_type="item"` 的发现（如 `trace_chain_broken` / `topology_unbound`）点击「图谱定位」→ `/topology?item=<id>`；TopologyView 读取目标对象类型，自动切换到包含该类型的视角、选中该节点并高亮其上下游路径、顶部显示定位来源提示。若目标对象不在任一拓扑视角角色范围内（如安全链 FSR/ECU），展示引导面板并提供「在追溯图谱中查看」按钮（`/trace?start=<id>`）。
- 路由 `/topology` + TopBar「Topology」导航。

**验收对照**

- 无写死 SID：TopologyView 仅出现逻辑角色名（`SOA_Service` / `Controller` 等 role_mappings 键）与阶段展示文案，不含任何 ItemType SID（扫描确认）。
- 未配置角色 → 引导配置面板：Synthetic Demo 的 roles.json 有 10 个角色，缺 `Connector` → 切到网络拓扑视角即显示引导面板（逐阶段列出映射状态 + 配置示例），而非空白页；SOA 视角三角色齐全 → 正常渲染。
- 真实数据实测：SOA 视角 12 节点（SVC 3 + IFC 4 + EP 5）/ 9 边（PT_SVC_IFC 4 + PT_IFC_EP 5）；网络视角忽略缺失 Connector 后 11 节点（EP 5 + VLAN 3 + CTRL 3）/ 8 边（PT_EP_VLAN 5 + PT_VLAN_CTRL 3）。
- 检查跳转实测：构造 `topology_unbound` 发现 5 条，target_type=item、target_id 为 EP 对象 ID → 导航 `/topology?item=<id>` 自动落到 SOA 视角「部署」阶段并高亮该 EP。

**测试与验证**

```bash
cd apps/web && npm run build      # tsc 严格 + vite 通过（TopologyView 独立 13.7KB chunk）
```
- 逻辑验证：用真实 API 数据脚本模拟数据装配（节点/边计数如上）；Vite dev server 模块转换 200；Checks 发现项目标类型经真实 checks run 确认。

**未覆盖 / 边界**

- 拓扑视角每类型最多加载 200 个对象、视图总计 250 个（超出有告警）；超大数据量场景需要后端子图接口优化。
- 网络视角因 demo 角色映射缺 `Connector`，需点「仅查看已配置阶段」或补映射后才能看图。
- 分支基于 `feat/task-016-trace-graph`（需要 GraphCanvas 等图谱组件），PR 目标分支为 TASK-016 分支。

### TASK-018 → Review

**完成了什么**

- 后端 `core/security.py`：PBKDF2-SHA256 口令哈希（标准库）+ HS256 JWT 签发/校验（hmac，无新增依赖）+ `get_current_user` 依赖（Bearer 头；SSE 场景兼容 `?access_token=`）+ 401 统一错误（`not_authenticated` / `invalid_token` / `user_inactive`）。
- 路由保护：`api/v1/router.py` 除 `/health` 与 `/auth/*` 外全部挂 `Depends(get_current_user)`。
- `api/v1/auth.py`：`POST /auth/login`（**库中无任何用户时首次登录用 `admin/admin123` 自动引导创建管理员**，账号来自 settings `bootstrap_admin_*`）、`GET /auth/me`、`POST /auth/users`（管理员）、`GET /auth/users`（管理员）。
- `api/v1/acls.py`：`GET/PUT /workspaces/{wid}/libraries/{lid}/acls`、`DELETE .../acls/{acl_id}`；仅全局管理员或 Library admin 可管理；PUT 按 (library, principal) upsert；写 audit `grant_acl` / `revoke_acl`。
- `services/versioning.py`：权限层级 read<write<release<admin（admin 绕过；用户直授 + 用户组继承）；无 Library 归属对象登录即可写；**已发布冻结对象写操作一律 409 `item_frozen` + `details.next_action="create_new_version"`**；`update_item`/`release_item`/`create_new_version`/`create_draft_item`/`create_edge`/`update_edge`/`delete_edge` 全部写 `audit_logs`（before/after 快照，前端据此做 JSON Diff）；属性浅合并（`null` 值删除键）；新版本 `version_num+1`、`is_latest` 切换、派生唯一 `external_xid`（原 ID-vN）。
- `api/v1/editing.py`：`POST /items`（草稿）、`PATCH /items/{id}`、`POST /items/{id}/release`、`POST /items/{id}/new-version`、`GET /items/{id}/history`（版本列表 + 审计）、`POST /parts`、`PATCH /parts/{id}`、`DELETE /parts/{id}`、`GET /audit-logs`（按对象过滤）。
- 前端：
  - 登录态：`api/authToken.ts` + `stores/authStore.ts`；`api.ts` 所有请求自动带 `Authorization: Bearer`，401 自动清态跳 `#/login`；导入上传/SSE `?access_token=` 同步鉴权；`pages/Login.tsx`（默认提示 admin/admin123）；`App.tsx` 增加 `/login` 与 `RequireAuth` 守卫；TopBar 显示当前用户 + 退出。
  - `components/ItemEditDrawer.tsx`：按类型绑定定义动态渲染属性表单（enum 下拉 / bool / int/float 校验 / 文本）；保存走 PATCH；**命中 409 时展示「无法原地修改」面板 + 「创建新版本（Create New Version）」按钮**；403 显示无权限提示。
  - `components/HistoryDrawer.tsx`：版本列表（v 号 / 状态 / latest / 冻结标记）+ 审计日志（动作中文标签、操作者、时间、原因）+ 变更前后 JSON Diff 表（flat 展开 `attributes.*`，红/绿标注）。
  - `components/ItemDetail.tsx`：头部新增「编辑 / 发布 / 历史」按钮与结果横幅（409 时直接给「创建新版本」按钮）；创建新版本后自动切换到新草稿；`Explorer` 传入 `onSelect` 实现切换。
- 依赖：无新增第三方包（JWT/口令哈希均用标准库）。`schema.d.ts` 已用新分支后端重新生成。

**验收对照**

- 已发布节点 `PATCH` → **409 Conflict** + `error.code="item_frozen"` + `details.next_action="create_new_version"`：pytest `test_published_item_patch_409_and_new_version` 逐项断言；真实服务冒烟同样返回 409 + next_action ✓。
- 无 `write` 权限用户 → **403 Forbidden**：`test_acl_forbidden_for_user_without_write`（viewer 无 ACL → 403 details.required=write；editor 授 write 后可改；write 不足以 release → 403 required=release；升级 release 后成功）✓。
- 边编辑/冻结保护：`test_edge_editing_and_frozen_owner`（草稿 owner 创建/编辑/删除边 → 200/204，owner Release 后改/删 → 409 next_action）✓。
- 草稿创建与权限：`test_draft_item_creation_and_permissions`（admin 创建 201 / 重复 xid 409 / 无授权用户 403）✓。
- 鉴权：`test_auth_jwt_flow_and_guard`（无令牌 401、错密码 401、篡改令牌 401、/auth/me）✓；`test_user_management_admin_only`（管理员建用户、重名 409、普通用户建用户 403）✓。

**测试与验证**

```bash
cd apps/api && .venv/Scripts/python -m pytest    # 64 passed（58 base + 6 新增；本分支不含 PR #10 的 export/views 7 例）
cd apps/web && npm run build                     # tsc 严格 + vite 通过
```

**未覆盖 / 边界**

- 默认管理员 `admin/admin123` 仅为本地开发引导（可通过环境变量 `BOOTSTRAP_ADMIN_USERNAME/PASSWORD` 覆盖）；生产需修改 `JWT_SECRET` 并关闭默认口令。
- ACL 读权限目前未对全部只读端点做行级过滤（读接口要求登录但不按 Library 屏蔽）；写/发布路径已完整执行 Library ACL。
- 前端未提供 ACL 管理界面（用接口/文档操作）；组 ACL 已在解析逻辑中支持但未提供组管理 UI。
- 现有测试夹具 `migrated_client` 已自动以 admin 登录；旧断言「users 表计数 == 1」改为按用户名断言 tester 仍在。
- 分支堆叠关系：`feat/task-018-auth-acl-versioning` 基于 `feat/task-017-topology-soa`（TASK-017）→ `feat/task-016-trace-graph`（TASK-016）→ main；合并顺序建议 #10（015）→ #11（016）→ #12（017）→ #13（018）。
