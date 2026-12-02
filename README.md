# AI 模拟面试

一个面向实习与校招准备的自部署面试练习工具。根据目标岗位、招聘 JD、可选简历和学习资料开展文字或语音面试，通过追问、逐题复盘和专项练习帮助你发现回答中的不足。

[使用指南](docs/使用指南.md) · [贡献指南](CONTRIBUTING.md) · [MIT 许可证](LICENSE)

### 60 秒看一次完整练习

[![演示预览：自然开场、回答与追问、原文依据和专项练习](docs/media/demo-preview.gif)](docs/media/demo.mp4)

[观看完整演示（MP4，1080p）](docs/media/demo.mp4) · [下载视频](docs/media/demo.mp4?raw=1)

真实页面录制，使用合成回答和模拟模型，部分操作已剪辑；展示使用流程，评分与响应速度仅为演示。视频带中文字幕，无需声音。

## 功能

- 岗位与简历：选择岗位模板或自定义 JD，上传文字版 PDF / DOCX 简历，核对解析结果后用于面试。
- 面试练习：支持文字作答、语音转写与播报、连续追问，以及断线后的会话恢复。
- 复盘反馈：结合已提交回答生成报告、展示原文依据，并从薄弱项进入 5 / 10 分钟专项练习。
- 知识库与题库：上传学习资料、检索和引用问答、生成与审核题目，并选择用于面试的内容。
- 服务配置：连接兼容 OpenAI Chat Completions 的云端或本地服务，分别配置面试、评估、报告、解析及语音任务。

当前主要面向个人部署使用。扫描件 OCR、公开注册与邀请、任意代码执行、向量检索尚未提供；语音兼容性和延迟取决于浏览器、设备及所选服务。

## 快速开始

准备 Docker Desktop，或 Docker Engine 与 Compose v2 插件；宿主机还需要 Bash 和 Python 3.10+。以下命令在项目根目录执行。Windows 使用者建议通过 WSL2 运行 Bash 脚本。

```bash
bash scripts/docker.sh
```

首次运行会准备 `.env`、为缺失的数据库密码生成随机值，并创建持久化加密密钥，无需先复制 `.env.example`。脚本启动 PostgreSQL 16 和 Redis 7，在本机构建并启动前端、API 与 Celery worker。首次构建需要联网下载镜像和依赖；已有配置与密钥会保留。

服务就绪后访问 [http://localhost:3000](http://localhost:3000)。macOS 也可双击根目录的 [一键启动.command](一键启动.command)；服务在后台运行，关闭终端窗口不会停止容器。

如需使用其他页面端口，在启动前运行配置脚本，例如改为 `3002`：

```bash
python3 scripts/configure-docker.py --port 3002
bash scripts/docker.sh
```

脚本会同步页面端口及对应的浏览器来源配置。使用自有域名时可参考 [Caddy 反向代理示例](deploy/Caddyfile)，并按[使用指南](docs/使用指南.md)配置 HTTPS 和浏览器来源。

## 第一次练习

1. 打开页面，创建本地管理员账号。
2. 在初始化向导中添加模型服务，获取或填写模型名称，测试连接后保存并设为默认。也可以稍后到设置页完成配置。
3. 选择岗位或填写 JD；有简历时可先上传、核对并确认，也可直接开始不带简历的练习。
4. 新建面试，选择时长、难度和作答方式。首次可先用文字模式完成一场，再配置语音。
5. 结束后查看报告和逐题复盘，选择需要改进的方向继续专项练习。

模型和语音服务由部署者自行配置。使用云端服务时，相关请求由该服务处理，调用费用按所选服务计收。模型连接、语音试听和失败重试的操作见 [使用指南](docs/使用指南.md)。

## 知识库与示例资料

可在「知识库与题库」中创建自己的资料库，上传 PDF、DOCX、Markdown、TXT 或粘贴文本。资料问答采用关键词检索并展示引用，无需另配 Embedding 模型；生成的题目先保存为草稿，审核并启用后可用于面试。

页面上的「导入内置资料」会向当前账号添加两个示例知识库：「后端工程基础」含 12 份资料，「Agent 开发基础」含 8 份资料。导入过程不调用模型、不自动创建题目，相同内容重复导入会复用已有资料。知识库属于可选能力，不导入也可以练习面试。

你也可以导入自己有权使用的资料包，步骤见[使用指南](docs/使用指南.md#整理知识库与题库)。

## 日常使用与数据

在项目根目录查看服务、读取日志或停止运行：

```bash
docker compose ps
docker compose logs --tail=100 api worker
docker compose stop
```

停止后可用 `docker compose start` 恢复已有容器。更新源码前先按[备份与恢复](docs/使用指南.md#备份与恢复)备份数据，再运行 `bash scripts/docker.sh` 重建并启动。

PostgreSQL 保存账号、面试、报告、知识资料和题目；Redis 承担后台任务队列与共享限流。简历原文件、已保存的录音和加密密钥默认位于 `backend/data/`。删除数据库卷会丢失业务记录。

设置页提供个人数据导出与删除。相关简历内容、JD、对话或所选资料会按当前功能发送到你配置的模型服务，语音也可能使用外部服务。为他人部署时，请说明使用哪些服务、发送哪些数据以及如何删除记录。

## 开发与测试

开发环境建议使用 Node.js 24（与 CI 一致），并安装 pnpm 11.25.0、Python 3.12+、uv，以及 Docker 与 Compose。运行：

```bash
bash scripts/dev.sh
```

脚本在 Docker 中启动 PostgreSQL / Redis，在宿主机安装依赖并启动热重载前后端与 Celery worker / beat。默认前端为 `http://localhost:3000`，API 为 `http://127.0.0.1:8001`。按 Ctrl+C 停止本轮应用进程，数据库服务继续保留。开发入口与普通部署使用同一项目配置和数据服务；需要独立开发数据时应另行配置环境。

从完整 Docker 部署切换到开发模式前，先执行 `docker compose stop web api worker`，再运行开发脚本，避免两套应用同时处理同一队列。配置脚本中的 `--port` 调整 Docker 页面端口，宿主机开发前端仍默认使用 `3000`。

后端测试使用独立的临时数据库和队列：

```bash
bash scripts/test-backend.sh
bash scripts/test-backend.sh -q tests/test_knowledge.py
```

测试入口自动创建并清理 PostgreSQL / Redis。外部测试服务必须显式配置 `TEST_DATABASE_URL` 与 `TEST_REDIS_URL`。测试环境要求及前后端检查命令见[贡献指南](CONTRIBUTING.md)。

## 技术栈与目录

前端使用 Next.js、React 和 TypeScript；后端使用 FastAPI、SQLAlchemy 和 Alembic。开发、部署和测试统一使用 PostgreSQL 16 与 Redis 7，后台任务通过 Celery 执行。

```text
backend/            后端业务模块、迁移、测试和资料
frontend/           页面、业务组件、接口与前端测试
scripts/            启动、配置和隔离测试入口
deploy/             反向代理配置示例
docs/               使用指南与首页演示
docker-compose.yml  自部署服务编排
```

接口定义随源码提供：[REST API](backend/openapi.json) 和 [WebSocket 消息](backend/ws-schema.json)。

## 社区支持

- [LINUX DO](https://linux.do/)：交流使用经验、反馈问题与建议。

## 许可证与资料来源

项目原创代码采用 [MIT 许可证](LICENSE)，允许使用、修改、商用和再分发。分发代码副本或其实质性部分时，须保留版权声明和许可声明。

第三方依赖遵循各自的许可证。例如，解析 PDF 使用的 [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) 提供 AGPL 和商业许可，分发含它的应用或镜像时也需遵守其适用条款。自行导入的资料保留各自的来源和授权。
