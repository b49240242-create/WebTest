# 任务状态看板

> 维护规则见 `docs/conventions.md` §3：开工前改 `In Progress`，提交推送后改 `Review` 并附说明，审查通过后改 `Done`。
> 状态枚举：`Todo` / `In Progress` / `Review` / `Done` / `Blocked`。

## 总览

| 编号 | 任务 | 依赖 | 分支 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- |
| TASK-001 | Monorepo 骨架、`.gitignore` 与 Docker Compose | - | `feat/task-001-skeleton` | Review | 已按复审意见完成命名清理，待复审 |
| TASK-002 | 后端 FastAPI 基础框架、配置与健康检查 | TASK-001 | - | Todo | |
| TASK-003 | 前端 Vite + React + TS + OpenAPI 类型链路 | TASK-001, 002 | - | Todo | |
| TASK-004 | 核心数据库 Schema 与 Alembic 初始迁移 | TASK-002 | - | Todo | |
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
