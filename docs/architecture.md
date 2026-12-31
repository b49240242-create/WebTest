# Web-SWR 全栈总体架构设计方案

> **定位**：面向汽车电子与功能安全/AUTOSAR 工程场景的网页版 SystemWeaver（SWR）协同建模与分析平台。  
> **设计原则**：元模型配置驱动（零硬编码业务 SID）、双模数据源（SQLite 快照导入 + 生产级 PostgreSQL）、读写分离演进、端到端可追溯、前后端契约优先。  
> **适用仓库**：`G:\Workspace\Web-SWR`（对应 `WebTest` 协作仓，**公开仓严禁提交真实业务 `.sqlite`、`swHelp.xml` 或密钥**）。

---

## 1. 建设目标与边界

### 1.1 核心目标
1. **还原 SWR 核心心智模型**：完整抽象 `Library`（权限容器）、`ObjType / ItemType / PartType / AttributeType`（元模型）、`Item`（版本化节点）、`Part`（带类型与属性的有向边）、`Issue`（变更/问题）、`ViewConfig`（Grid/Graph/Document/Check 视图）。
2. **打通真实工程数据链路**：
   - 阶段一（只读分析与可视化）：支持导入 SWR 导出的 `.sqlite` 快照和 XML 导出包（`SystemWeaver5` XML），完成结构树浏览、端到端追溯、网络拓扑/SOA 链路可视化和一致性检查。
   - 阶段二（协同编辑与版本管理）：支持在线创建/修改草稿、发布冻结版本（Immutable Released Version）、权限校验（Library ACL）、审计日志与差异对比。
   - 阶段三（生态对接与自动化）：提供 REST / OpenAPI、ReqIF/Excel 导出导入，以及面向 AI 助手的只读/受控 MCP 接口思路（对齐 R53 `Utby` 的版本保护与投影返回理念）。
3. **非目标（首版不做）**：
   - 首版不复刻 Windows 桌面端 DevExpress 全部复杂 Ribbon/打印控件。
   - 首版不直接反向写入生产 SWR Server 数据库，仅通过导入快照或受控 API 同步。

### 1.2 核心约束
- **禁止硬编码业务 SID**：不同车厂/项目的 `ItemType`、`PartType`、`AttributeType` SID 与角色映射不同，必须由元模型表 + 可配置的 Role Mapping Profile（如 `roles.json`）驱动。
- **富文本兼容**：SWR 的 `Description` 常以二进制 RVF 格式存储（`<Binary>` Base64），解析层必须显式区分 `plain_text`、`rvf_raw`、`html_rendered`，**不得静默丢弃或假装纯文本已解析**。
- **版本不可变性**：`Released` 状态的 Item 禁止原地修改，任何编辑必须走 `Create New Version` 生成新草稿节点。

---

## 2. 总体技术架构

```text
┌────────────────────────────────────────────────────────────────────────────┐
│                        Browser / Web Frontend                              │
│  React 19 + TypeScript + Vite + Tailwind CSS + shadcn/ui                   │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐ ┌──────────────────────┐  │
│  │ Workspace   │ │ Data Grid   │ │ Graph/Topo  │ │ Admin / MetaModel    │  │
│  │ Tree & Nav  │ │ AG Grid /   │ │ React Flow  │ │ Designer & Checker   │  │
│  │ (Virtual)   │ │ TanStack    │ │ / ELKjs     │ │ (ACL / Roles / Logs) │  │
│  └──────┬──────┘ └──────┬──────┘ └──────┬──────┘ └──────────┬───────────┘  │
│         └───────────────┴───────┬───────┴───────────────────┘              │
│                 TanStack Query + Zustand + Zod Schema                      │
└─────────────────────────────────┼──────────────────────────────────────────┘
                                  │ HTTPS / REST (OpenAPI 3.1) + SSE (进度推送)
┌─────────────────────────────────▼──────────────────────────────────────────┐
│                        Backend API (FastAPI / Python 3.12)                 │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌───────────────────┐  │
│  │ Auth & ACL   │ │ MetaModel &  │ │ Graph / Path │ │ Import / Export   │  │
│  │ (JWT/RBAC +  │ │ Item/Part    │ │ Query Engine │ │ Workers (SQLite,  │  │
│  │ Library ACL) │ │ Service      │ │ (CTE / BFS)  │ │ SW XML, Excel)    │  │
│  └──────┬───────┘ └──────┬───────┘ └──────┬───────┘ └─────────┬─────────┘  │
│         └────────────────┴────────────────┼───────────────────┘            │
│                           SQLAlchemy 2.0 + Alembic                         │
└───────────────────────────────────────────┼────────────────────────────────┘
                                            │
┌───────────────────────────────────────────▼────────────────────────────────┐
│                        Data & Infrastructure Layer                         │
│  ┌──────────────────────┐  ┌──────────────────────┐  ┌──────────────────┐  │
│  │ Primary DB           │  │ Local / Snapshot     │  │ Object / File    │  │
│  │ PostgreSQL 16+       │  │ SQLite (Read-only    │  │ Storage (S3/MinIO│  │
│  │ (JSONB + ltree/CTE)  │  │ import source)       │  │ or local ./data) │  │
│  └──────────────────────┘  └──────────────────────┘  └──────────────────┘  │
└────────────────────────────────────────────────────────────────────────────┘
```

### 2.1 技术选型理由
| 层级 | 选型 | 理由 |
| --- | --- | --- |
| **后端框架** | **Python 3.12 + FastAPI + Pydantic v2** | 生态最适合处理 SQLite 快照、XML 流式解析（`lxml`）、RVF/富文本解析、Excel/ReqIF 导入导出；自动生成 OpenAPI 3.1 契约，方便前后端并行开发与联调。 |
| **ORM / 迁移** | **SQLAlchemy 2.0 + Alembic** | 兼容 SQLite（单机开发/CI 测试）与 PostgreSQL（生产多用户并发写与 JSONB 索引），实现平滑切换。 |
| **主数据库** | **开发态 SQLite → 生产态 PostgreSQL 16+** | PostgreSQL 的 `JSONB`（动态属性）、`WITH RECURSIVE`（路径查询与多跳追溯）、部分索引与行级并发写能力直接对应 SWR R53 演进方向。 |
| **前端框架** | **React 19 + TypeScript + Vite** | 生态成熟、热更新快；结合 `TanStack Table / Virtual` 可流畅承载万级节点树与属性表格。 |
| **图谱与拓扑** | **React Flow (`@xyflow/react`) + `elkjs`** | 原生支持分层自动布局（ELK Layered）、自定义节点/端口/VLAN 连线、缩放平移、小地图与链路高亮，非常适合 HARA→SG→FSC→FSR→ECU 及网络拓扑全链路。 |
| **状态与通信** | **TanStack Query + Zustand + openapi-typescript** | 服务端缓存与失效由 TanStack Query 管理，UI 状态（选中节点、分栏宽度、当前视图 Tab）由 Zustand 管理，类型由后端 OpenAPI 自动生成，消除前后端字段漂移。 |

---

## 3. 核心数据模型设计（Relational + MetaModel-Driven）

为了同时支持“灵活的元模型扩展”与“高性能 SQL 多跳追溯”，采用 **强类型核心表 + `JSONB` 属性载荷 + 显式关系边表** 的混合模型。

### 3.1 系统与元模型表（Meta Layer）
1. **`workspaces`**：多项目/多快照隔离容器（`id`, `name`, `source_type` [`sqlite`/`xml`/`native`], `schema_version`, `created_at`）。
2. **`meta_obj_types`**：基础对象类型（`workspace_id`, `sid`, `name`, `description`）。
3. **`meta_item_types`**：Item 类型定义（`id`, `workspace_id`, `sid`, `name`, `parent_sid`, `abstract`, `default_view_id`, `icon`, `description_plain`）。
4. **`meta_part_types`**：关系边类型定义（`id`, `workspace_id`, `sid`, `name`, `owner_item_type_sid`, `def_obj_type_sid`, `multiplicity`, `is_reference`, `description_plain`）。
5. **`meta_attribute_types`**：属性定义（`id`, `workspace_id`, `sid`, `name`, `data_type` [`string`/`int`/`float`/`bool`/`enum`/`date`/`text`/`xml`], `enum_values` JSONB, `default_value`, `is_multivalue`, `unit`, `description_plain`）。
6. **`meta_type_attributes`**：类型-属性绑定关系（绑定到 `ItemType` 或 `PartType`，含 `is_required`、`is_primary`、`sort_order`）。
7. **`role_mappings`**：可配置的项目角色映射表（将逻辑角色如 `SafetyGoal`、`HARA_Event`、`SOA_Service`、`ECU`、`VLAN` 映射到当前 `workspace` 的实际 SID，支持上传/切换 `roles.json`）。

### 3.2 实例与版本表（Instance Layer）
1. **`libraries`**：权限与归属容器（`id`, `workspace_id`, `parent_id`, `name`, `inherit_acl`, `description`）。
2. **`items`**：逻辑对象与版本化节点（对齐 SWR `xID` Handle + Version 概念）：
   - `id` (UUID PK)
   - `workspace_id`
   - `external_xid` (如 `x040000000013F2B7`, 同 workspace 唯一)
   - `lineage_id` (同一逻辑对象的多个版本共享同一个 `lineage_id`)
   - `item_type_sid` (FK → `meta_item_types`)
   - `library_id` (FK → `libraries`)
   - `name` (Indexed, GIN trigram for fuzzy search)
   - `version_label` / `version_num` (整数递增，支持定位 `is_latest`)
   - `status` (`InWork` / `InReview` / `Released` / `Deprecated`)
   - `is_frozen` (bool，`Released` 自动为 `true`)
   - `attributes` (JSONB，以 `attribute_sid` 为 key 存储强类型值，建立 GIN 索引)
   - `desc_format` (`none` / `plain` / `html` / `rvf_binary`)
   - `desc_plain` (TEXT，用于全文检索与摘要展示)
   - `desc_raw_ref` (对象存储 key 或 BLOB 引用，保留原始 RVF/HTML)
   - `owner_user_id`、`created_by`、`created_at`、`updated_at`
3. **`parts`**：有向带属性关系边（`owner_item` → `def_item`）：
   - `id` (UUID PK)
   - `workspace_id`
   - `external_xid` (可选，来自 SWR 快照)
   - `part_type_sid` (FK → `meta_part_types`)
   - `owner_item_id` (FK → `items.id`)
   - `def_item_id` (FK → `items.id`)
   - `part_name` (可选覆盖显示名)
   - `sort_order` (同 `owner` + `part_type` 下有序)
   - `attributes` (JSONB，如 ASIL 分配、路由参数、接口绑定、VLAN ID 等)
   - `created_at`
   - **关键索引**：`(workspace_id, owner_item_id, part_type_sid)`（下行展开）、`(workspace_id, def_item_id, part_type_sid)`（上行反查 `Where Used`）。

### 3.3 变更、视图与权限表（Governance Layer）
1. **`issues` & `issue_refs`**：问题/变更工单及其与 `items`/`parts` 的关联，支持状态机（`New` → `Assigned` → `Resolved` → `Closed`）。
2. **`view_configs`**：声明式视图配置（JSON Schema 化），对应 SWR 的 `XGRD`（Grid）、`XGRP`（Graph）、`XCHT`（Chart）、Consistency Check 规则。
3. **`consistency_runs` & `consistency_findings`**：记录每次一致性检查的规则版本、命中对象、严重度（`error`/`warning`/`info`）及修复建议。
4. **`users`, `groups`, `group_members`, `library_acls`**：基于 Library 继承的 RBAC/ACL（`read` / `write` / `release` / `admin`）。
5. **`audit_logs`**：全量写操作审计（操作人、时间、对象 `xID`、变更前后 JSON Diff、原因）。
6. **`import_jobs`**：异步导入任务状态表（`status`, `progress`, `stats_json`, `warnings_json`, `error_message`），通过 SSE 推送到前端。

---

## 4. 关键后端子系统设计

### 4.1 双模导入与解析引擎（`services/importer/`）
1. **SQLite 快照导入器**：
   - 采用**只读模式**（`file:path?mode=ro`）打开上传的 `.sqlite` 文件，先执行 **Schema 探测**（表清单、列结构、主键/外键关系、行数采样），再通过可插拔 Adapter 映射到标准中间格式（IR）。
   - 分批事务写入（Chunk size = 1,000），避免大文件 OOM；输出导入报告（导入的 `ItemType`/`PartType`/`Item`/`Part` 数量、未识别字段、孤立边告警）。
2. **SystemWeaver XML 流式导入器**：
   - 使用 `lxml.etree.iterparse` 流式解析 `<SystemWeaver5>`（应对 30MB~500MB+ 的导出包，如 `swHelp.xml`）。
   - 严格区分 `<Plain>` 与 `<Binary>` RVF 描述：若 `IncludePlainDescriptionsValue=False` 且仅有 `<Binary>`，入库时标记 `desc_format='rvf_binary'` 并记录告警，**绝不假装纯文本已提取**。
   - 同时保留原始 `<ExportConfig>`、`<ExportDate>`、`<ExportedItem>` 元数据到 `workspaces.metadata_json`。
3. **导入幂等性**：以 `(workspace_id, external_xid, version_label)` 作为幂等键，支持重复导入检测与差异提示。

### 4.2 查询与多跳追溯引擎（`services/query/`）
为避免首版过度设计完整脚本语言解释器，分两层演进：
- **V1 结构化路径查询 DSL（JSON / 简化 SPath 子集）**：
  - 支持常见轴操作：出边 `/PartTypeSID`、入边（反查）`<-PartTypeSID`、属性过滤 `[attr = 'value']`、类型过滤 `[:ItemTypeSID]`、深度上限 `max_depth`（默认 6，防环 `visited` 集合保护）。
  - 底层编译为 PostgreSQL `WITH RECURSIVE`（SQLite 亦兼容基础递归 CTE），单次请求强制限流 `max_nodes`（默认 500，可调至 2,000）并支持分页。
- **V2 SPath 兼容层**：逐步补充 `Select`、`OrderBy`、`Matches`、`HasPart`、`HasAttribute` 等常用算子。

### 4.3 一致性检查引擎（`services/checker/`）
规则以声明式 JSON/YAML 注册（可热加载、可按 `role_mapping` 复用），预置核心规则包：
- **通用元模型完整性**：悬空 `Part`（`def_item` 缺失）、`PartType` 不匹配、`def_obj` 类型非法、必填属性缺失、枚举值非法。
- **功能安全追溯完整性**：SG 无关联 HARA/Hazardous Event、SG 无下级 FSR/FSC、ASIL 等级继承冲突（子级缺失或低于父级未标注 Decomposition）。
- **SOA / 网络拓扑完整性**：Service 无 Interface/Deployment、Endpoint 未绑定 VLAN/Controller、VLAN ID 冲突。

### 4.4 REST API 契约（`/api/v1`）
| 模块 | 关键端点 | 说明 |
| --- | --- | --- |
| **Workspace & 导入** | `POST /workspaces/import/sqlite`、`POST /workspaces/import/xml`、`GET /jobs/{id}/events` (SSE) | 上传快照并实时推送解析进度与告警 |
| **元模型** | `GET /workspaces/{wid}/meta/summary`、`GET /meta/item-types`、`GET /meta/part-types`、`GET/PUT /meta/role-mappings` | 支撑树、表单、筛选器与角色映射动态渲染 |
| **对象与树** | `GET /items/{id}`、`GET /items/{id}/children`、`GET /items/{id}/references`、`GET /items/search` | 懒加载结构树、反查引用、模糊检索 |
| **编辑与版本** | `POST /items`、`PATCH /items/{id}`、`POST /items/{id}/versions`、`POST /items/{id}/release` | 仅草稿可改；已发布对象强制走 `New Version` |
| **关系边** | `POST /parts`、`PATCH /parts/{id}`、`DELETE /parts/{id}` | 自动校验 `PartType` 与 `multiplicity` 合法性 |
| **追溯与拓扑** | `POST /query/trace`、`POST /query/path`、`POST /query/topology` | 输出 `{ nodes, edges, truncated, warnings }` 供前端直接绘图 |
| **视图与检查** | `GET/POST /views`、`POST /views/{id}/execute`、`POST /checks/run`、`GET /checks/{run_id}/findings` | 动态执行 Grid / Graph / 一致性检查 |
| **导出** | `POST /export/excel`、`POST /export/json` | 导出追溯矩阵与结构化报告 |

---

## 5. 前端信息架构与核心交互（`apps/web/`）

采用 **经典 IDE / SWR 工作台三栏布局**，支持拖拽分栏与暗/亮主题：

1. **顶部工具栏（Top Bar）**：
   - Workspace / 快照切换器（清晰标识当前是 `Read-Only Snapshot` 还是 `Editable Workspace`）
   - 全局快速搜索（支持按名称、`xID`、SID 模糊查找，`Ctrl+K`）
   - 数据导入入口、一致性检查状态徽章、当前用户与角色
2. **左侧导航栏（Left Rail + Tree）**：
   - 视图切换：`概览指标`、`结构树浏览器`、`元模型字典`、`端到端追溯`、`网络/SOA 拓扑`、`Grid/矩阵视图`、`一致性检查`、`导入与管理`
   - 懒加载虚拟滚动树（`TanStack Virtual`），节点旁显示类型图标、版本号、状态徽章（草稿/已发布）
3. **主工作区（Center Canvas）**：
   - **Overview 仪表盘**：对象统计、类型分布、孤立节点率、检查告警摘要
   - **Item 详情与编辑**：属性动态表单（完全依据 `meta_attribute_types` 渲染枚举/数字/文本/单位）、富文本描述（若为 `rvf_binary` 明确显示“原始 RVF 二进制，尚未提取纯文本”提示与下载原始块按钮，绝不留空误导用户）
   - **Configurable Grid**：支持动态列（属性、关联数量、状态、引用）、排序、筛选、分组、CSV/Excel 导出
   - **Interactive Trace & Topology Graph**：基于 `React Flow + elkjs` 的分层拓扑/追溯画布；支持按 `PartType` 开关边、点击节点高亮上下游全链路、右侧抽屉联动查看属性
   - **Consistency Report**：按严重度过滤，点击问题行直接定位到树和图谱中的目标节点
4. **右侧上下文检查器（Inspector Drawer）**：
   - 当前选中节点/边的元模型定义、入边（Where Used）、出边（Parts）、版本历史与 Diff、关联 Issue、审计记录。

### 5.1 前端防空页与健壮性原则
- **严禁空白渲染**：任何 Tab（尤其是动态视图与图谱）必须具备清晰的 `Loading`、`Empty`（含原因和引导操作）、`ErrorBoundary` 状态，杜绝因单一数据结构缺字段导致整个页面白屏。
- **契约校验**：关键接口响应在开发/调试态使用 `zod` 或 TypeScript 严格类型校验，避免静默 `undefined`。

---

## 6. 权限、安全与非功能设计

1. **认证与授权**：
   - V1 支持本地 JWT 登录（开发态可配单机匿名只读模式，显式标注）。
   - V2 对接企业 OIDC / Entra ID（对齐 SWR R53 REST API 的认证演进）。
   - 权限粒度：`Library` 级 ACL（支持父子继承 + 局部覆盖）决定 `Item` 读写与发布权限。
2. **数据安全与脱敏**：
   - 公开仓库（`WebTest`）**只允许存放源码、脱敏测试夹具（synthetic fixtures）和文档**。
   - 上传的 `.sqlite` 与 `.xml` 统一存储在忽略目录 `./data/uploads/`，设置大小上限与路径穿越防护（禁用用户可控路径拼接）。
3. **性能基线目标**：
   - 50,000 个 Item / 100,000 条 Part 的快照导入 < 30 秒（分批事务）。
   - 结构树单层懒加载 P95 < 150ms；3~4 跳追溯子图（≤ 500 节点）P95 < 500ms。
   - 前端图谱渲染 300 节点 / 500 边帧率流畅（禁用不必要的全量重排，启用节点记忆化）。

---

## 7. 推荐仓库目录结构

```text
Web-SWR/
├── docs/
│   ├── architecture.md          # 本文档
│   └── conventions.md           # 协作规范与安全红线
├── tasks/
│   ├── STATUS.md                # 任务看板状态
│   └── tasks.md                 # 全量任务拆解与验收标准
├── apps/
│   ├── api/                     # FastAPI 后端
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   ├── core/            # config, db, security, logging
│   │   │   ├── models/          # SQLAlchemy 模型
│   │   │   ├── schemas/         # Pydantic DTO
│   │   │   ├── api/v1/          # 路由层
│   │   │   ├── services/        # importer, query, checker, export
│   │   │   └── migrations/      # Alembic 迁移脚本
│   │   ├── tests/               # pytest 单元与集成测试
│   │   └── pyproject.toml
│   └── web/                     # React + TS 前端
│       ├── src/
│       │   ├── api/             # OpenAPI 生成类型 + fetch/query hooks
│       │   ├── components/      # 通用 UI、Tree、Grid、Graph、Inspector
│       │   ├── pages/           # Overview, Explorer, Trace, Topology, Meta, Checks
│       │   ├── stores/          # Zustand 状态
│       │   └── main.tsx
│       ├── tests/               # Vitest / Playwright 关键流程
│       └── package.json
├── fixtures/
│   └── synthetic_demo/          # 完全脱敏的合成最小演示数据（可安全提交）
├── docker-compose.yml           # 一键启动 PostgreSQL + api + web
├── .env.example                 # 环境变量模板（严禁提交真实 .env）
├── .gitignore
└── README.md
```

---

## 8. 演进路线（从 MVP 到生产）

| 阶段 | 里程碑 | 核心交付 |
| --- | --- | --- |
| **Phase 0** | 工程骨架与契约 | Monorepo 结构、Docker Compose、FastAPI 健康检查、React 工作台空壳、OpenAPI 类型生成打通 |
| **Phase 1** | 元模型与数据导入 | DB Schema + Alembic 迁移、SQLite 只读导入器、SWR XML 流式导入器（含 RVF 告警）、合成测试夹具 |
| **Phase 2** | 核心查询与只读 API | 元模型 API、懒加载树/引用/检索、多跳追溯 CTE 引擎、一致性检查引擎与基础规则包 |
| **Phase 3** | 前端浏览与矩阵视图 | 三栏工作台、Overview 仪表盘、虚拟树、动态属性表单、Configurable Grid + Excel 导出 |
| **Phase 4** | 图谱与拓扑全链路 | React Flow + ELKjs 追溯画布、SOA/网络拓扑全链路视图、一致性检查定位联动 |
| **Phase 5** | 协同编辑、权限与生产化 | 认证与 Library ACL、版本化编辑与发布冻结、Audit Log Diff、PostgreSQL 压测与 CI/CD |
