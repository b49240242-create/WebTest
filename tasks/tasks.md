# WebTest 全量任务拆解与验收清单（WorkBuddy 执行版）

> **协作说明**：本清单与 `docs/architecture.md` 一一对应。WorkBuddy 按依赖顺序拉分支执行，每完成一个任务更新 `tasks/STATUS.md` 并推送到仓库；推送后交由我读取仓库做代码审查与验收。  
> **安全底线**：所有测试和演示只能使用 `fixtures/synthetic_demo/` 下的**脱敏合成数据**，禁止向公开仓提交真实 `.sqlite`、`model-export*.xml` 或 `.env`。

---

## 任务状态总览（同步维护到 `tasks/STATUS.md`）

| 编号 | 阶段 | 任务名称 | 依赖 | 预估粒度 |
| --- | --- | --- | --- | --- |
| TASK-001 | M0 | Monorepo 骨架、`.gitignore` 与 Docker Compose | - | 小 |
| TASK-002 | M0 | 后端 FastAPI 基础框架、配置与健康检查 | TASK-001 | 小 |
| TASK-003 | M0 | 前端 Vite + React + TS + OpenAPI 类型链路 | TASK-001, 002 | 小 |
| TASK-004 | M1 | 核心数据库 Schema 与 Alembic 初始迁移 | TASK-002 | 中 |
| TASK-005 | M1 | 脱敏合成测试夹具生成脚本（`synthetic_demo`） | TASK-004 | 小 |
| TASK-006 | M1 | SQLite 快照只读导入器与 Schema 探测 | TASK-004, 005 | 大 |
| TASK-007 | M1 | ModelExchange XML 流式导入器（含 RVF 告警标记） | TASK-004, 005 | 大 |
| TASK-008 | M2 | Workspace / 元模型 / 角色映射 API | TASK-004 | 中 |
| TASK-009 | M2 | Item / 树懒加载 / 反向引用 / 模糊搜索 API | TASK-004, 008 | 中 |
| TASK-010 | M2 | 多跳追溯与路径查询引擎（递归 CTE + 防环） | TASK-009 | 大 |
| TASK-011 | M2 | 一致性检查引擎与预置规则包 | TASK-008, 009 | 中 |
| TASK-012 | M3 | 前端三栏工作台壳体、ErrorBoundary 与路由 | TASK-003 | 中 |
| TASK-013 | M3 | Overview 仪表盘与异步导入弹窗（SSE 进度） | TASK-006, 007, 012 | 中 |
| TASK-014 | M3 | 虚拟化结构树、动态属性面板与 RVF 提示 | TASK-009, 012 | 大 |
| TASK-015 | M3 | Configurable Grid 矩阵视图与 Excel 导出 | TASK-009, 012 | 中 |
| TASK-016 | M4 | 端到端追溯图谱画布（React Flow + ELKjs） | TASK-010, 012 | 大 |
| TASK-017 | M4 | SOA 与网络拓扑全链路视图 + 联动定位 | TASK-010, 016 | 大 |
| TASK-018 | M5 | 认证/Library ACL、版本化编辑发布与审计日志 | TASK-009, 014 | 大 |

---

## M0：工程骨架与前后端契约

### TASK-001：Monorepo 骨架、`.gitignore` 与 Docker Compose
- **目标**：搭建 `apps/api`、`apps/web`、`docs`、`tasks`、`fixtures` 标准目录；提供 `.env.example`、`docker-compose.yml`（PostgreSQL 16 + api + web）及完善的 `.gitignore`。
- **改动范围**：根目录配置文件与空目录占位。
- **验收标准**：
  - `.gitignore` 明确忽略 `*.sqlite`、`*.db`、`model-export*.xml`、`*.gridview.xml`、`*.graphview.xml`、`data/`、`.env`、`node_modules/`、`dist/`、`.venv/`、`__pycache__/`。
  - `docker compose config` 校验通过，无语法错误。

### TASK-002：后端 FastAPI 基础框架、配置与健康检查
- **目标**：初始化 Python 3.12 + FastAPI 项目（`pyproject.toml`）、Pydantic Settings 配置加载、统一异常响应格式、SQLAlchemy 2.0 异步/同步连接池（兼容 SQLite 与 PostgreSQL）。
- **改动范围**：`apps/api/`。
- **关键接口**：`GET /api/v1/health`（返回 `{ status, db_connected, db_dialect, version }`）。
- **验收标准**：
  - 本地 SQLite 模式下启动无报错，`/docs` 与 `/openapi.json` 可正常访问。
  - `pytest` 运行健康检查用例通过。

### TASK-003：前端 Vite + React + TS + OpenAPI 类型链路
- **目标**：初始化 React 19 + TypeScript + Vite + Tailwind CSS + shadcn/ui + TanStack Query + Zustand，配置 `openapi-typescript` 脚本从后端 `/openapi.json` 自动生成 `src/api/schema.d.ts`。
- **改动范围**：`apps/web/`。
- **验收标准**：
  - `npm run build` 零 TypeScript 错误。
  - 首页能请求 `/api/v1/health` 并正确展示连通状态与后端版本。

---

## M1：数据模型与双模导入引擎

### TASK-004：核心数据库 Schema 与 Alembic 初始迁移
- **目标**：严格按 `docs/architecture.md` 第 3 节实现 ORM 模型与首个 Alembic 迁移脚本，覆盖 `workspaces`、`meta_*`、`role_mappings`、`libraries`、`items`、`parts`、`issues`、`view_configs`、`consistency_*`、`audit_logs`、`import_jobs` 及核心复合索引。
- **改动范围**：`apps/api/app/models/`、`apps/api/app/migrations/`。
- **验收标准**：
  - 在空 SQLite 和 PostgreSQL（如本地可用）上执行 `alembic upgrade head` 与 `downgrade base` 均成功。
  - `items` 包含 `lineage_id`、`version_num`、`status`、`is_frozen`、`desc_format`、`desc_plain` 字段。

### TASK-005：脱敏合成测试夹具生成脚本（`synthetic_demo`）
- **目标**：编写脚本生成完全脱敏的最小可运行测试夹具（包含约 30~50 个模拟节点、完整 `HARA → SG → FSC → FSR → ECU` 与 `SOA Service → Interface → Endpoint → VLAN → Controller` 链路、以及模拟的 `<ModelExchange>` XML 样例，其中刻意包含 2 条只有 `<Binary>` RVF 没有 `<Plain>` 的描述以验证告警逻辑）。
- **改动范围**：`fixtures/synthetic_demo/`。
- **验收标准**：
  - 夹具不含任何真实公司名、真实人名或专有业务数据。
  - 后续导入器、追溯引擎、一致性检查测试均可直接引用该夹具。

### TASK-006：SQLite 快照只读导入器与 Schema 探测
- **目标**：实现只读模式（`mode=ro`）打开上传的 `.sqlite` 文件，自动探测表结构/行数/外键，并通过可配置 Adapter 映射导入 `workspaces` / `meta_*` / `items` / `parts`；支持异步任务表 `import_jobs` 进度更新。
- **改动范围**：`apps/api/app/services/importer/sqlite_importer.py`、对应路由 `POST /api/v1/workspaces/import/sqlite`。
- **验收标准**：
  - 写入使用分批事务（chunk=1000），重复导入同一快照具备幂等提示。
  - 导入完成后返回统计摘要（各表导入条数、未映射列、悬空边数量与耗时）。
  - 单测覆盖合成 SQLite 快照导入与损坏文件/非法扩展名拦截。

### TASK-007：ModelExchange XML 流式导入器（含 RVF 告警标记）
- **目标**：使用 `lxml.etree.iterparse` 流式解析 `<ModelExchange>` XML（支持大文件，避免整树载入内存），解析 `<Info>`、`<Meta>`（`ObjTypes`/`ItemTypes`/`PartTypes`/`AttributeTypes`）和 `<Items>`。
- **改动范围**：`apps/api/app/services/importer/sw_xml_importer.py`、对应路由 `POST /api/v1/workspaces/import/xml`。
- **验收标准**：
  - 若 `<Description>` 仅有 `<Binary>` 而无 `<Plain>`，必须设置 `desc_format='rvf_binary'` 并写入导入告警，**不得写入空字符串冒充已解析**。
  - 单测验证合成 XML 中的 `ExportConfig`、元模型统计及 RVF 告警准确性。

---

## M2：后端核心查询、追溯与检查 API

### TASK-008：Workspace / 元模型 / 角色映射 API
- **目标**：实现 Workspace 列表/详情/删除、元模型统计与类型字典查询、`role_mappings` 的读取与更新（支持上传 JSON 映射配置）。
- **改动范围**：`apps/api/app/api/v1/meta.py`、`workspaces.py`。
- **验收标准**：
  - 前端可仅凭这些接口动态获知所有 `ItemType`、`PartType`、`AttributeType` 与枚举值，无需硬编码 SID。

### TASK-009：Item / 树懒加载 / 反向引用 / 模糊搜索 API
- **目标**：实现单对象详情、下行子节点分组懒加载（`/children`）、上行反向引用（`/references` / Where Used）、全局模糊搜索（支持名称 / `external_xid` / `item_type_sid` / `status` 过滤与分页）。
- **改动范围**：`apps/api/app/api/v1/items.py`。
- **验收标准**：
  - 分页参数严格校验，大结构下返回 `has_more` / `total`。
  - 单测覆盖正常查询、不存在 404、空子节点返回。

### TASK-010：多跳追溯与路径查询引擎（递归 CTE + 防环）
- **目标**：实现 `POST /api/v1/query/trace` 和 `POST /api/v1/query/path`，支持从起点节点出发按指定 `PartTypeSID` 白名单/黑名单、方向（`out`/`in`/`both`）、`max_depth`（默认 6，上限 12）与 `max_nodes`（默认 500）返回 `{ nodes, edges, truncated, warnings }`。
- **改动范围**：`apps/api/app/services/query/trace_engine.py`、`apps/api/app/api/v1/query.py`。
- **验收标准**：
  - 图存在环路（A→B→A）时不会死循环，且正确返回结果。
  - 超出 `max_nodes` 时优雅截断并置 `truncated: true`。

### TASK-011：一致性检查引擎与预置规则包
- **目标**：实现声明式检查引擎与预置规则（悬空边、类型不匹配、必填属性缺失、枚举非法、功能安全追溯断链、SOA/网络拓扑未绑定检查），结果持久化到 `consistency_runs` 和 `consistency_findings`。
- **改动范围**：`apps/api/app/services/checker/`、`apps/api/app/api/v1/checks.py`。
- **验收标准**：
  - 对合成夹具运行检查能准确检出预设缺陷（如故意断开的 FSR 或未绑定 VLAN 的 Endpoint）。

---

## M3：前端工作台与数据浏览

### TASK-012：前端三栏工作台壳体、ErrorBoundary 与路由
- **目标**：实现顶部工具栏（Workspace 切换、全局搜索 `Ctrl+K`、导入按钮）、左侧导航栏、可拖拽三栏布局、右侧 Inspector 抽屉，以及统一的 `ErrorBoundary`、`Loading`、`Empty` 组件。
- **改动范围**：`apps/web/src/components/layout/`、`src/pages/`。
- **验收标准**：
  - 所有 Tab 切换流畅，任何子视图异常都不会导致整页白屏。

### TASK-013：Overview 仪表盘与异步导入弹窗（SSE 进度）
- **目标**：实现概览指标卡（Item/Part/类型分布/检查告警统计）和文件上传导入弹窗（`.sqlite` / `.xml`），通过 SSE 实时展示解析阶段、进度与导入后告警列表。
- **改动范围**：`apps/web/src/pages/Overview.tsx`、`src/components/ImportModal.tsx`。
- **验收标准**：
  - 导入完成自动刷新 Workspace 列表与统计数据；RVF 二进制告警清晰可见。

### TASK-014：虚拟化结构树、动态属性面板与 RVF 提示
- **目标**：使用 `TanStack Virtual` 实现懒加载结构树；右侧/中间详情页依据 `meta_attribute_types` 动态渲染属性；当 `desc_format === 'rvf_binary'` 时展示明确提示与说明（避免显示空白误导用户）。
- **改动范围**：`apps/web/src/pages/Explorer.tsx`、`src/components/StructureTree.tsx`、`src/components/ItemDetail.tsx`。
- **验收标准**：
  - 模拟 2,000+ 节点树滚动流畅无明显卡顿。
  - 点击节点同步更新 Inspector 的上下游引用列表。

### TASK-015：Configurable Grid 矩阵视图与 Excel 导出
- **目标**：基于 `TanStack Table` 实现可配置列（属性、状态、版本、关联计数）的矩阵视图，支持筛选/排序/保存视图配置到后端，以及调用后端 `POST /api/v1/export/excel` 下载 `.xlsx`。
- **改动范围**：`apps/web/src/pages/GridView.tsx`、后端 `apps/api/app/services/export/excel_exporter.py`。
- **验收标准**：
  - 导出的 `.xlsx` 包含表头样式、筛选器和来源元数据工作表。

---

## M4：可视化图谱与拓扑全链路

### TASK-016：端到端追溯图谱画布（React Flow + ELKjs）
- **目标**：将 `POST /api/v1/query/trace` 的返回渲染为分层有向图（ELK Layered 自动布局），支持节点类型色标、按 `PartType` 过滤连线、点击节点高亮上下游整条路径、缩放/自适应/小地图及点击联动 Inspector。
- **改动范围**：`apps/web/src/pages/TraceGraph.tsx`、`src/components/graph/`。
- **验收标准**：
  - 当 `truncated: true` 时画布顶部有明显提示条。
  - 从 `HARA` 点击可清晰高亮至对应 `SG`、`FSC`、`FSR`、`ECU`。

### TASK-017：SOA 与网络拓扑全链路视图 + 联动定位
- **目标**：复用图谱核心组件，新增角色驱动的 `Topology & SOA` 专题视图（支持切换“服务定义→设计→部署”与“Controller→Endpoint→VLAN→Connector”视角），并支持从一致性检查报告一键跳转高亮对应问题节点。
- **改动范围**：`apps/web/src/pages/TopologyView.tsx`、`src/pages/ChecksView.tsx`。
- **验收标准**：
  - 视图无写死 SID，完全读取当前 Workspace 的 `role_mappings`。
  - 任一角色未配置映射时展示友好的引导配置面板，而非空白页。

---

## M5：协同编辑、权限与生产化

### TASK-018：认证/Library ACL、版本化编辑发布与审计日志
- **目标**：接入 JWT 认证与 Library 级 ACL（`read`/`write`/`release`/`admin`）；支持创建草稿、编辑属性/边、`Release` 冻结版本（`is_frozen=true` 禁止原地修改，提示 `Create New Version`）；每次写操作自动记录 `audit_logs`（含 JSON Diff）并在前端展示版本历史与差异对比。
- **改动范围**：`apps/api/app/core/security.py`、`services/versioning.py`、`api/v1/auth.py`、前端登录/编辑/历史 Diff 抽屉。
- **验收标准**：
  - 单测严格验证：已发布节点 `PATCH` 返回 `409 Conflict` 并附带 `next_action: "create_new_version"` 提示；无 `write` 权限用户返回 `403 Forbidden`。
