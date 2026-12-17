# AI掘金头条

面向 H5 的新闻阅读练习项目。游客可以浏览本地模拟新闻，登录后可以收藏、管理历史、阅读站内通知和设置个人偏好。

**后端骨架 0.1.0** 提供应用存活检查、MySQL 和 Redis 异步连接检查。首版 Alembic 迁移已覆盖 7 张业务表。29 个业务接口和 298 个业务测试场景待实现。AI 问答安排在第二阶段。

## 本地 MySQL 与 Redis

下文适用于本地开发。单机部署请单独使用 [生产部署说明](docs/deployment.md) 和 [生产编排](compose.prod.yaml)，不要将本地配置叠加到生产环境。

在项目根目录使用 [compose.yaml](compose.yaml) 管理 `ai-news-hub` 组。两个服务各有独立的数据卷。FastAPI 目前在宿主机运行，存活检查无需启动这组服务。

| 服务 | 宿主机地址 | 容器网络地址 | 本地配置 |
|---|---|---|---|
| MySQL 8.4 | 127.0.0.1:3307 | mysql:3306 | 数据库 ai_news_hub，应用用户 ai_news |
| Redis 7 | 127.0.0.1:6380 | redis:6379 | 开启 AOF，未设密码，仅供本机开发 |

首次启动前，若根目录没有 `.env`，按 [.env.example](.env.example) 填写两个不同的随机密码。Compose 和后端共用根目录 `.env` 中的 `AI_NEWS_MYSQL_PASSWORD`。应用使用普通账号，配置模型忽略管理员密码。MySQL 仅在空数据卷首次启动时初始化库和账号，修改文件不会重置已有密码。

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

### 验证 MySQL 异步连接

打开 [数据库检查](http://127.0.0.1:8000/health/db)。它执行 `SELECT 1`，成功时返回 HTTP 200 和业务码 0。未配置密码、连接失败或查询超时时返回 HTTP 503 和业务码 50001。应用的 [存活检查](http://127.0.0.1:8000/health) 独立运行。

1. [应用入口](backend/app/main.py) 在启动时创建异步引擎和会话工厂。每个应用进程有自己的连接池，首次查询时才连接 MySQL。应用退出时释放连接池。
2. [会话依赖](backend/app/db/session.py) 为需要数据库的请求创建 AsyncSession，处理结束后关闭会话。业务层负责事务提交，未提交的事务会随会话关闭而回滚。
3. [数据库检查路由](backend/app/api/health.py) 通过 Depends 获取会话。SQLAlchemy 管理会话和连接池，aiomysql 驱动负责与 MySQL 通信。此查询无需建表。

### 验证 Redis 异步连接

打开 [Redis 检查](http://127.0.0.1:8000/health/redis)。接口只执行 PING，正常返回 HTTP 200 和业务码 0。连接失败或超过 3 秒返回 HTTP 503 和业务码 50001。它不依赖 MySQL，也不会创建缓存键。

[Redis 客户端](backend/app/db/redis.py) 由应用启动时创建，首次执行命令时连接。每个进程共用一个客户端及其连接池，最多 20 个连接。请求通过 `Depends(get_redis)` 取得客户端，应用退出时统一关闭。开发默认连接 `127.0.0.1:6380`，生产编排通过 `AI_NEWS_REDIS_HOST` 和 `AI_NEWS_REDIS_PORT` 切换到 `redis:6379`。

后续新闻缓存会在写入时设置过期时间。公共缓存不可用时可回源 MySQL，登录会话无法核验时返回 503。两类业务逻辑尚未实现。

### 阅读 ORM 模型

先对照[数据库设计](docs/database.md)阅读 [User](backend/app/models/user.py)，再看[新闻与分类](backend/app/models/news.py)和[收藏与历史](backend/app/models/activity.py)。[公共列定义](backend/app/models/base.py)统一无符号整数和时间字段。每个新建的 MySQL 应用连接使用 UTC。

从 `app.models` 导入 `Base` 后，`Base.metadata` 包含全部 7 张表。应用启动不自动建表。可在 backend 目录运行 `uv run python -m pytest tests/test_models.py tests/test_migrations.py -q` 离线检查模型和迁移。

### 数据库迁移

在 `backend/` 下执行。迁移复用应用的 MySQL 配置。首次初始化前核对目标库，已有数据时先备份。以下命令依次预览从空库开始的完整 SQL、应用待执行的迁移、查看当前版本、检查模型差异。

```sh
uv run alembic upgrade head --sql
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

[首版迁移](backend/alembic/versions/0001_initial_schema.py) 对应版本 `0001`。Alembic 使用 `alembic_version` 记录版本。后续修改 ORM 后运行 `uv run alembic revision --autogenerate -m "描述变更"`，审查新文件的升级、降级逻辑再执行升级。重点核对重命名、CHECK、默认值和数据保留。已发布的版本保持不变。

用 `uv run alembic downgrade 0001:base --sql` 仅预览首版回滚。实际回滚会删除七张业务表和其中的数据。MySQL 迁移中途失败时先核对实际结构和版本，避免直接重试或强行标记成功。

### 统一响应和异常

普通业务路由使用 [Success[T]](backend/app/schemas/response.py) 声明返回类型。创建资源时在路由上设置 HTTP 201，成功业务码始终为 0。无结果时显式传入 `data=None`，空列表传入 `data=[]`。

业务层通过 `raise BusinessError(Error.NEWS_NOT_FOUND)` 等方式报告已知错误。[错误码表](backend/app/core/errors.py) 对应 [接口契约](docs/api.md)。限流错误传入 `retry_after` 秒数，响应头与响应体保持一致。

[全局处理器](backend/app/core/handlers.py) 为请求生成 `X-Request-ID`。参数校验仅返回字段名和提示，内部异常记录请求 ID、路由模板及异常类型。前端根据业务码分支，排障时提供响应头里的请求 ID。Swagger 和 OpenAPI 保持原格式。

本地访问一个不存在的路径即可查看真实的错误响应。更多场景见 [响应测试](backend/tests/test_responses.py)，其中的演示路由仅在测试期间注册。

### 密码哈希与验证

[密码工具](backend/app/core/passwords.py) 提供两个异步函数。注册和改密完成新密码校验后，调用 `await hash_password(password)`，只把返回的完整 Argon2id 编码保存到 `users.password_hash`。每次生成的随机盐已包含在编码中，不需要额外的盐字段。

登录时使用 `await verify_password(password, user.password_hash)`，不要裁剪空格或重新生成哈希做字符串比较。密码不匹配或编码损坏时返回 `False`。密码与哈希均不应写入日志或响应。

密码计算在工作线程中执行，当前每次使用 64 MiB，每个应用进程最多同时执行两次。上线前结合目标机器的内存与响应时间复测。新密码长度、常见弱密码检查和登录限流将在业务接口中实现。

在 backend 目录执行 `uv run python -m pytest tests/test_passwords.py -q`，无需启动数据库。

### 自动化检查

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

在 `backend/` 下可参考 [.env.example](backend/.env.example) 新建 `.env`。同一项配置按进程环境变量、`backend/.env`、根目录 `.env`、代码默认值的顺序取值。配置文件路径由配置模块定位，与启动目录无关。

| 配置项 | 默认值 | 作用 |
|---|---|---|
| `AI_NEWS_APP_NAME` | AI掘金头条 | Swagger 页面标题，不能为空或全为空格 |
| `AI_NEWS_DEBUG` | false | 控制 FastAPI 调试信息，仅限本机调试时开启。代码热重载由启动参数 `--reload` 控制 |

试着在 `backend/.env` 写入 `AI_NEWS_APP_NAME=本地新闻站`，手动重启后端，刷新 Swagger 查看标题变化。若填入 `AI_NEWS_DEBUG=maybe`，应用会在启动时报告校验错误。改回 `false` 后再启动。

本机配置文件已由 `.gitignore` 排除。示例文件只保留可公开的配置值。

## 文档导航

| 要解决的问题 | 文档 |
|---|---|
| 如何配置域名、证书、生产服务并验收？ | [生产部署](docs/deployment.md) |
| 哪些页面需要登录？第一版验收什么？ | [产品需求](docs/requirements.md) |
| 请求经过哪些模块？会话、事务和缓存如何协作？ | [系统架构](docs/architecture.md) |
| 字段、索引、外键和数据生命周期如何定义？ | [数据库设计](docs/database.md) |
| H5 发什么请求，如何解析响应和错误？ | [接口契约](docs/api.md) |
| 如何验证异常、并发和前端交互？ | [测试场景](docs/test-cases.md) |

## 工程计划

同一项目根目录下，`docs/` 保存设计文档，`backend/` 用 uv 管理 Python 依赖。后续 `frontend/` 用 pnpm 管理 React 应用。Compose 管理 MySQL 和 Redis，后端已接入两项服务。

建议先打通注册 → 登录 → 查询设置，验证身份和事务边界。再导入模拟新闻，打通详情 → 浏览上报 → 收藏 → 个人中心。最后验证多设备退出、缓存失效和并发写入。
