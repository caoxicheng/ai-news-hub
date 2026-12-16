# AI掘金头条

面向 H5 的新闻阅读练习项目。游客可以浏览本地模拟新闻，登录后可以收藏、管理历史、阅读站内通知和设置个人偏好。

**后端骨架 0.1.0** 提供独立的应用存活检查。V1 规划的 7 张表、29 个业务接口和 298 个业务测试场景尚未实现。AI 问答安排在第二阶段。

## 本地 MySQL 与 Redis

在项目根目录使用 [compose.yaml](compose.yaml) 管理 `ai-news-hub` 组。两个服务各有独立的数据卷。FastAPI 目前在宿主机运行，存活检查无需启动这组服务。

| 服务 | 宿主机地址 | 容器网络地址 | 本地配置 |
|---|---|---|---|
| MySQL 8.4 | 127.0.0.1:3307 | mysql:3306 | 数据库 ai_news_hub，应用用户 ai_news |
| Redis 7 | 127.0.0.1:6380 | redis:6379 | 开启 AOF，未设密码，仅供本机开发 |

首次启动前，若根目录没有 `.env`，按 [.env.example](.env.example) 填写两个不同的随机密码。根目录 `.env` 供 Compose 读取，`backend/.env` 供 FastAPI 读取。应用只使用普通账号。MySQL 仅在空数据卷首次启动时初始化库和账号，修改文件不会重置已有密码。

在项目根目录启动并检查服务。

```sh
docker compose up -d --wait
docker compose ps
docker compose exec redis redis-cli ping
docker compose exec mysql mysql -u ai_news -p ai_news_hub
```

Redis 应返回 `PONG`。MySQL 提示输入密码时使用根目录 `.env` 的 `AI_NEWS_MYSQL_PASSWORD`。执行 `exit` 退出客户端。开发结束可用 `docker compose stop` 停止这组服务并保留数据。

## 启动后端

在项目根目录打开终端，使用 uv 和 Python 3.12。当前无需数据库或环境变量。

```sh
cd "backend"
uv sync --locked
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

访问 [Swagger UI](http://127.0.0.1:8000/docs)，展开 GET /health，点击 Try it out 和 Execute。预期 HTTP 200、code 为 0。也可直接打开[存活检查](http://127.0.0.1:8000/health)或 [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)。根路径没有页面。终端按 Ctrl+C 停止服务。

在 backend 目录运行以下检查。

```sh
uv run python -m pytest -q
uv run ruff check .
uv run ruff format --check .
```

| 文件 | 用途 |
|---|---|
| `backend/pyproject.toml` | 声明运行依赖和开发依赖，对应前端 package.json 的依赖管理职责 |
| `backend/uv.lock` | 锁定解析结果，类似 pnpm-lock.yaml |
| `backend/.python-version` | 指定项目 Python 3.12 |
| `backend/.venv/` | 本机隔离环境。IDE 解释器选其中的 bin/python，使用 uv run 无需手动激活 |
| `backend/app/main.py` | app.main 指向此模块，冒号后的 app 是 FastAPI 实例 |
| `backend/tests/test_main.py` | 验证存活响应和 OpenAPI 路径 |

## 后端分层与配置

从一次 `GET /health` 请求看各文件的职责。

1. 启动时，[配置模块](backend/app/core/config.py) 读取并校验配置。[应用入口](backend/app/main.py) 调用 `create_app` 创建应用并注册路由。
2. 收到请求时，[健康检查路由](backend/app/api/health.py) 处理请求，返回 [HealthResponse](backend/app/schemas/health.py) 定义的响应。
3. 存活检查不访问外部服务。后续有业务规则时再添加 services，有数据库读写时再添加 repositories。

### 本地配置练习

在 `backend/` 下可参考 [.env.example](backend/.env.example) 新建 `.env`。同一项配置按进程环境变量、`backend/.env`、代码默认值的顺序取值。配置文件路径由配置模块定位，与启动目录无关。

| 配置项 | 默认值 | 作用 |
|---|---|---|
| `AI_NEWS_APP_NAME` | AI掘金头条 | Swagger 页面标题，不能为空或全为空格 |
| `AI_NEWS_DEBUG` | false | 控制 FastAPI 调试信息，仅限本机调试时开启。代码热重载由启动参数 `--reload` 控制 |

试着在 `backend/.env` 写入 `AI_NEWS_APP_NAME=本地新闻站`，手动重启后端，刷新 Swagger 查看标题变化。若填入 `AI_NEWS_DEBUG=maybe`，应用会在启动时报告校验错误。改回 `false` 后再启动。

本机配置文件已由 `.gitignore` 排除。示例文件只保留可公开的配置值。

## 文档导航

| 要解决的问题 | 文档 |
|---|---|
| 哪些页面需要登录？第一版验收什么？ | [产品需求](docs/requirements.md) |
| 请求经过哪些模块？会话、事务和缓存如何协作？ | [系统架构](docs/architecture.md) |
| 字段、索引、外键和数据生命周期如何定义？ | [数据库设计](docs/database.md) |
| H5 发什么请求，如何解析响应和错误？ | [接口契约](docs/api.md) |
| 如何验证异常、并发和前端交互？ | [测试场景](docs/test-cases.md) |

## 工程计划

同一项目根目录下，`docs/` 保存设计文档，`backend/` 用 uv 管理 Python 依赖。后续 `frontend/` 用 pnpm 管理 React 应用。Compose 管理 MySQL 和 Redis，后端连接将在后续接入。

建议先打通注册 → 登录 → 查询设置，验证身份和事务边界。再导入模拟新闻，打通详情 → 浏览上报 → 收藏 → 个人中心。最后验证多设备退出、缓存失效和并发写入。
