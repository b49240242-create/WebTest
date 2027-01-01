# WebTest

> 面向汽车电子与功能安全 / AUTOSAR 工程场景的网页版协同建模与分析平台（元模型驱动：Item / Part / Attribute / 追溯链路）。
> 设计文档：`docs/architecture.md`；协作规范：`docs/conventions.md`；任务清单：`tasks/tasks.md`。

## 仓库定位

| 层 | 目录 | 说明 |
| --- | --- | --- |
| 文档与契约 | `docs/` | 架构设计、协作规范 |
| 任务与状态 | `tasks/` | `tasks.md` 任务拆解，`STATUS.md` 任务状态看板 |
| 后端 API | `apps/api/` | Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic |
| 前端 Web | `apps/web/` | React 19 + TypeScript + Vite + Tailwind CSS |
| 合成夹具 | `fixtures/synthetic_demo/` | 完全脱敏的合成演示数据（可安全提交） |

## 当前进度

- [x] TASK-001 Monorepo 骨架、`.gitignore` 与 Docker Compose
- [x] TASK-002 后端 FastAPI 基础框架、配置与健康检查
- [x] TASK-003 前端 Vite + React + TS + OpenAPI 类型链路
- [x] TASK-004 核心数据库 Schema 与 Alembic 初始迁移
- [x] TASK-005 脱敏合成测试夹具生成脚本（`fixtures/synthetic_demo/`，`python fixtures/synthetic_demo/generate_synthetic_demo.py` 重新生成）
- [x] TASK-006 SQLite 快照只读导入器与 Schema 探测（`POST /api/v1/workspaces/import/sqlite`）
- [x] TASK-007 ModelExchange XML 流式导入器（`POST /api/v1/workspaces/import/xml`，lxml 流式解析 + RVF 告警）
- [x] TASK-008 Workspace / 元模型字典 / 角色映射 API（`GET/DELETE /api/v1/workspaces/{id}`、`/meta/*`、`role-mappings`）
- [x] TASK-009 Item 搜索 / 详情 / 树懒加载 / Where Used（`/workspaces/{id}/items*`）
- [x] TASK-010 多跳追溯与路径查询（`POST /api/v1/query/trace`、`/query/path`，递归 CTE + 防环）
- [x] TASK-011 一致性检查引擎与预置规则包（`/workspaces/{id}/checks/*`）
- [x] TASK-012 前端三栏工作台壳体、ErrorBoundary 与路由
- [x] TASK-013 Overview 仪表盘与异步导入弹窗（`mode=async` + SSE `GET /api/v1/import-jobs/{job_id}/events`）
- [x] TASK-014 虚拟化结构树、动态属性面板与 RVF 提示
- [x] TASK-016 端到端追溯图谱画布（React Flow + ELKjs：分层布局 / 类型色标 / PartType 过滤 / 点击高亮 / 小地图 / Inspector 联动）
- [x] TASK-017 SOA 与网络拓扑全链路视图 + 联动定位（Topology & SOA 双视角，角色映射驱动，检查发现项一键跳转高亮）
- [x] TASK-018 认证 / Library ACL、版本化编辑发布与审计日志（JWT 登录、编辑/发布/历史 Diff 抽屉；已发布对象 409 Create New Version）
- 其余任务见 `tasks/STATUS.md`

## 本地启动（依赖 Docker Compose）

```bash
cp .env.example .env
docker compose config        # 校验编排文件
docker compose up -d         # 启动 PostgreSQL 16 + api + web
```

- 数据库：`localhost:5432`（默认 `webtest / webtest`，见 `.env.example`）
- 后端 API：`http://localhost:8000`（`/api/v1/health`）
- 数据库迁移：`cd apps/api && alembic upgrade head`（默认读 `DATABASE_URL`，无则用 `./data/webtest.dev.db`）
- 导入 SQLite 快照：`POST /api/v1/workspaces/import/sqlite`（multipart `file`，可选 `adapter` JSON / `workspace_name`；重复导入同一快照返回 200 与 `idempotent=true`）
- 导入 ModelExchange XML：`POST /api/v1/workspaces/import/xml`（multipart `file`，可选 `workspace_name`；lxml 流式解析，RVF 二进制描述标 `rvf_binary` 且 `desc_plain=NULL` 并写告警，原始负载落盘 `DATA_DIR/rvf/<workspace_id>/`；重复导入同文件返回 200 与 `idempotent=true`）
- Workspace 管理：`GET /api/v1/workspaces`（`limit`/`offset`/`source_type` 过滤）、`GET /api/v1/workspaces/{id}`（含计数与类型分布）、`DELETE /api/v1/workspaces/{id}`（按依赖顺序清理全部关联行 + `DATA_DIR/rvf/<workspace_id>/`）
- 元模型字典：`GET /api/v1/workspaces/{id}/meta/summary`、`/meta/dictionary`、`/meta/item-types`、`/meta/part-types`、`/meta/attribute-types`、`/meta/obj-types`、`/meta/enums`、`GET /api/v1/meta/enums`（前端零硬编码 SID）
- 角色映射：`GET/PUT /api/v1/workspaces/{id}/meta/role-mappings`（PUT 请求体与 `roles.json` 同构，全量替换并校验 `target_sid`）、`POST .../meta/role-mappings/import`（上传 `.json` 文件）
- Item 查询：`GET .../items`（`q` 名称/xid 模糊 + `item_type_sid`/`status` 过滤 + 分页 `has_more`）、`GET .../items/{id}`（详情 + 绑定属性定义）、`GET .../items/{id}/children`（按 PartType 分组懒加载）、`GET .../items/{id}/references`（Where Used）
- 追溯查询：`POST /api/v1/query/trace`（递归 CTE、方向 out/in/both、PartType 白/黑名单、`max_depth` 上限 12、`max_nodes` 截断）、`POST /api/v1/query/path`（BFS 最短路径，防环）
- 一致性检查：`GET .../checks/rules`（预置规则包）、`POST .../checks/run`（执行并持久化）、`GET .../checks/runs`、`GET .../checks/runs/{run_id}`（findings 分页）
- 异步导入：`POST /api/v1/workspaces/import/{sqlite|xml}` 传 `mode=async` 返回 202 与 `job_id`；`GET /api/v1/import-jobs/{job_id}` 查询状态、`GET /api/v1/import-jobs/{job_id}/events` SSE 进度流（progress 到 done/failed）
- 前端：`http://localhost:5173`（`apps/web` 下 `npm run dev`；首页展示后端健康状态）

## 安全红线

本仓库为 **Public（公开）** 仓库，只允许存放源码、脱敏测试夹具与文档。严禁提交真实业务 `.sqlite` 快照、`model-export*.xml` 导出包、`.env`、任何凭据或未脱敏的客户数据（详见 `docs/conventions.md` §4）。
