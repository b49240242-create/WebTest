# WebTest 仓库协作规范与安全红线

## 1. 协作角色分工
- **架构与审查端（Gemini）**：负责维护 `docs/architecture.md`、`tasks/tasks.md`、接口契约评审、代码审查（读取推送后的仓库代码，核验实现与验收标准）。
- **执行与提交端（WorkBuddy）**：负责按 `TASK-xxx` 编号拉分支编写代码、运行单测/构建检查、`git commit` 并 `git push` 到远程仓库。
- **项目负责人（你）**：负责在两者之间同步任务指令、合并 PR、管理本机环境与私有数据。

## 2. Git 分支与提交规范
- **主分支**：`main`（保持随时可构建、测试通过）。
- **任务分支**：`feat/task-001-skeleton`、`feat/task-006-sqlite-importer`、`fix/...`。
- **提交信息（Conventional Commits）**：
  - `feat(api): implement sqlite read-only importer (TASK-006)`
  - `feat(web): add virtualized structure tree (TASK-014)`
  - `fix(query): prevent cycle infinite loop in trace CTE`
  - `docs: update TASK-006 status to Review`

## 3. 每轮交接 SOP
1. 开始任务前，在 `tasks/STATUS.md` 将对应任务标记为 `In Progress`。
2. 编码完成后，本地至少运行：
   - 后端：`pytest`
   - 前端：`npm run build`
3. 提交推送后，在 `tasks/STATUS.md` 更新为 `Review` 并附简短说明（完成了什么、未覆盖的边界、如何验证）。
4. 通知架构端读取仓库最新状态进行 Review，通过后改为 `Done` 并合并 `main`。

## 4. 公开仓库安全红线（严禁提交）
由于 `WebTest` 为 **Public（公开）** 仓库，以下文件**绝对禁止**提交：
- 真实业务或客户项目的 `.sqlite` / `.db` 数据库快照
- 导出的 `model-export*.xml` 或任何专有工具 XML 导出包
- `.env`、API Token、SSH 私钥、数据库密码
- 真实公司名称、真实员工邮箱/ID、未脱敏的汽车项目需求与架构图

## 5. 推荐 `.gitignore`
```gitignore
# Python
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
.ruff_cache/

# Node / Web
node_modules/
dist/
.vite/
*.local

# Env & Secrets
.env
.env.*
!.env.example

# Sensitive / Local Data
data/
uploads/
*.sqlite
*.sqlite3
*.db
*.db-wal
*.db-shm
model-export*.xml
*.gridview.xml
*.graphview.xml

# IDE / OS
.vscode/
.idea/
.DS_Store
Thumbs.db
```
