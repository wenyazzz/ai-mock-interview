# 贡献指南

安装和首次练习见 [README](README.md)，模型配置、数据导出和备份见 [使用指南](docs/使用指南.md)。交流和文档使用简体中文。

## 准备开发环境

准备 Git、Bash、Python 3.12、uv、Node.js 24、pnpm 11.25.0 和带 Compose v2 的 Docker。从项目根目录运行：

```bash
bash scripts/dev.sh
```

开发脚本按锁文件安装依赖，在 Docker 中启动 PostgreSQL 16 和 Redis 7，在宿主机运行前后端、Celery worker 和 beat。默认页面位于 `http://localhost:3000`，API 位于 `http://127.0.0.1:8001`。如果此前已通过 Docker 启动整套应用，先在同一项目执行 `docker compose stop web api worker`，避免两套服务共用同一队列。按 Ctrl+C 停止本轮开发进程，数据库和 Redis 容器继续运行。

## 实现与验证

后端业务放在 [backend/app/modules](backend/app/modules)：路由处理请求，服务处理业务规则，数据访问放在所属模块的 repository。前端页面通过 [frontend/src/modules](frontend/src/modules) 中的 `api.ts` 调用服务。变更模块边界时运行后端架构检查和前端 `pnpm lint`。

在项目根目录运行后端测试。可执行全套测试，也可传入测试文件名：

```bash
bash scripts/test-backend.sh
bash scripts/test-backend.sh -q tests/test_foundation.py
```

脚本会创建并清理临时 PostgreSQL、Redis 和数据目录。若使用自己的测试服务，必须同时指定 `TEST_DATABASE_URL`（库名以 `_test` 结尾，角色具有 `CREATEDB` 权限）和 `TEST_REDIS_URL`（独立 Redis 的 `/15`）。测试会重建这些表并清空测试用 Redis，请勿连接日常数据。

按改动范围运行以下检查。完整的隔离服务配置和 Playwright 浏览器测试步骤见 [GitHub Actions 工作流](.github/workflows/ci.yml)。

```bash
cd backend
uv run python scripts/check_architecture.py
uv run ruff check app tests alembic
uv run mypy app

cd ../frontend
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

接口有变化时，在 `backend` 下运行 `uv run python ../scripts/export-openapi.py` 和 `uv run python scripts/export_ws_schema.py`，再在 `frontend` 下运行 `pnpm gen:api` 和 `pnpm gen:ws`。数据库结构有变化时，新增 Alembic 迁移，并验证空库初始化及从旧版本升级。

## 提交与资料来源

每个 PR 集中解决一个问题，说明改动前后的行为和实际运行的检查。提交说明采用 `类型: 做了什么`。首次报告问题时，请附复现步骤、环境和可分享的示例。

提交前检查差异，避免包含 `.env`、密钥、数据库导出、真实简历、录音和账号数据。测试材料使用合成内容；日志和截图只保留验证所需信息。

本项目原创代码采用 [MIT 许可证](LICENSE)。第三方依赖和资料沿用各自的条款；引入时注明来源、版本、许可和必要署名，并保留上游要求的 LICENSE / NOTICE。无公开分发授权的材料请勿随 PR 提交。
