# AI 掘金头条

一个可以直接追问新闻原文的移动端阅读应用。用 React 和 FastAPI 实现，内置 8 个分类、400 篇模拟新闻，支持接入本地大模型。

游客可以浏览、搜索新闻和查看热点。登录后可以收藏、管理浏览历史、查看通知、调整个人设置，也可以在新闻助手里连续提问，点击引用卡片回到报道。

[快速启动](#快速启动) · [接入本地模型](#接入本地模型) · [助手实现](docs/news-agent.md) · [接口文档](docs/api.md) · [生产部署](docs/deployment.md)

## 试试这几组对话

| 先问 | 再问或操作 | 可以验证什么 |
| --- | --- | --- |
| 哪篇旧手机观察候鸟的报道提到了 144 条建议？ | 他们第二阶段还会做什么？ | 打开引用卡片，核对原文中的数字和后续计划 |
| 今天有什么热门新闻？ | 第二篇主要讲了什么？ | 助手能按上轮引用定位文章，即使榜单顺序发生变化 |
| 我可以叫你小A吗？ | 新建会话，问“你叫什么？” | 同一账号可以跨会话保留称呼，发送“忘记称呼”可清除 |
| 月工资 15000 元，每月存 30%，一年能存多少？ | 查看计算结果 | 每月存 4500 元，一年共 54000 元，可观察模型的工具调用过程 |

新闻和榜单只使用站内模拟数据。热点按累计阅读量排序，不代表真实世界的实时热度。

## 为什么要同时搜向量和全文

以第一组问题为例，目标报道是 [新闻 10023](http://localhost:5173/news/10023)。文章第二段写着“组织者从回访问卷中挑出144条具体建议”。向量索引只编码标题和导语，能找到围绕旧手机与候鸟的报道，却看不到第二段的数字。

在 400 篇模拟新闻的一次本地实验中，同一篇报道的名次如下。

| 检索方式 | 目标报道排名 |
| --- | ---: |
| 标题与导语的向量检索 | 4 |
| 标题与全文的 BM25 检索 | 1 |
| RRF 融合两路排名 | 3 |
| 融合后按正文数字匹配重排 | 1 |

如果只给模型前三篇，单独用向量检索就会漏掉证据。这道题里，全文检索已经能命中第一名，融合后反而退到第三。数字重排让包含关键数字的报道重新排到最前。这个结果只描述该样例，更多对照见[混合检索实验](docs/ai-15-hybrid.md)。

## 一次提问如何得到回答

```mermaid
flowchart TD
    UI["React H5"] -->|POST| API["FastAPI · 鉴权与会话检查"]
    API --> Agent["新闻助手"]
    Agent -->|榜单或指定文章| DB["MySQL · 可见新闻"]
    Agent <-->|Function Calling| Model["本地对话模型"]
    Agent --> Tools["时间与计算工具"]
    Agent --> Search["主题检索"]
    Search --> Vec["Ollama + Qdrant"]
    Search --> Text["全文 BM25"]
    Vec --> Rank["RRF 融合与数字重排"]
    Text --> Rank
    Rank --> Answer["根据候选原文生成回答"]
    Answer --> Check["校验引用、原文片段和数字"]
    Check -->|SSE 推送已校验要点| UI
```

- **工具调用**　[工具注册表](backend/app/ai/tools.py) 用 Pydantic 描述时间、计算、搜索、热点、最新和文章详情六种工具。[助手](backend/app/ai/agent.py) 校验调用 ID 和参数，每轮最多执行 4 批、共 6 次调用。明确的榜单请求直接查库。
- **引用与流式响应**　[证据校验](backend/app/ai/evidence.py) 通过后逐条推送新闻要点。普通聊天整条返回。前端收到 `done` 后才确认问答已保存。引文匹配只能说明原文存在，推断是否合理仍需核对。
- **会话与记忆**　[会话接口](backend/app/api/chats.py) 读取最近 12 轮，用 `turns` 检测并发续聊冲突。[称呼偏好](backend/app/ai/memory.py) 按账号单独保存，删除会话会保留偏好。

当前主题检索最多扫描最近 1000 篇可见新闻，适合本地小规模实验。向量服务不可用时仍可走关键词检索。

## 快速启动

准备 Docker Compose、Python 3.12、uv、Node.js 22.22 和 pnpm 10。先启动基础应用，无需下载模型。以下命令按 macOS 或 Linux 终端编写。

### 配置本地服务

```sh
git clone https://github.com/caoxicheng/ai-news-hub.git
cd ai-news-hub
cp -n .env.example .env
cp -n backend/.env.example backend/.env
```

用 `openssl rand -hex 32` 分别生成三个不同的随机值，按下表填写。已有配置可直接复用。

| 文件 | 需要填写的内容 |
| --- | --- |
| [根目录 .env 模板](.env.example) | 填写 `AI_NEWS_MYSQL_PASSWORD` 和 `AI_NEWS_MYSQL_ROOT_PASSWORD`，首次初始化数据卷时生效 |
| [backend/.env 模板](backend/.env.example) | 取消 `AI_NEWS_JWT_SECRET` 的注释并填写密钥。本机 HTTP 调试时取消 `AI_NEWS_COOKIE_SECURE=false` 的注释 |

```sh
docker compose up -d --wait
cd backend
uv sync --locked
uv run --locked alembic upgrade head
```

默认启动 MySQL（本机 3307）与 Redis（本机 6380）。迁移会在本地开发库创建业务表。

### 本地新闻模拟数据

继续在 `backend/` 中执行。第一条命令只预览，第二条补齐本地缺失的分类与新闻，并跳过模拟公告。

```sh
uv run --locked python -m scripts.seed_news
uv run --locked python -m scripts.seed_news --apply --no-notices
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 启动 H5

另开终端，从仓库根目录运行。

```sh
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开[首页](http://localhost:5173/)浏览新闻，注册登录后进入[新闻助手](http://localhost:5173/chat)。未配置对话模型时，可以使用规则工具和原文检索。排查连接问题可分别打开 [API 文档](http://127.0.0.1:8000/docs)、[数据库检查](http://127.0.0.1:8000/health/db)和 [Redis 检查](http://127.0.0.1:8000/health/redis)。

## 接入本地模型

**对话生成**　启动支持原生工具调用的 OpenAI 兼容服务。项目默认使用 Strata。在 `backend/.env` 填写 `AI_NEWS_STRATA_URL`（默认 `http://127.0.0.1:18500/v1`）、实际模型名 `AI_NEWS_STRATA_MODEL` 和服务密钥 `AI_NEWS_STRATA_KEY`，然后重启后端。对话内容会发送到配置的推理服务，请使用可信地址，密钥仅放在后端。

**向量检索**　启动本机 Ollama 后，从仓库根目录运行。默认使用 Ollama 的 11434 端口和 Qdrant 的 6333 端口。

```sh
docker compose --profile ai up -d qdrant
ollama pull qwen3-embedding:0.6b
cd backend
uv run --locked python -m app.ai.sync
uv run --locked python -m app.ai.sync --apply
```

[索引同步](backend/app/ai/sync.py) 默认预览。加上 `--apply` 后会按需创建集合，补齐缺失或变化的向量。下架内容由查询时的可见性检查过滤，旧向量仍会保留。

## 验证与开发

从仓库根目录运行单元测试和前端类型检查。

```sh
(cd backend && uv run --locked python -m pytest -q tests/test_*.py)
(cd frontend && pnpm check)
```

准备好模拟数据与向量索引后，在 `backend/` 运行 `uv run --locked python -m scripts.hybrid_news --full` 可复现上面的检索实验。

| 想了解的内容 | 入口 |
| --- | --- |
| 页面、登录态、构建 | [React H5](frontend/README.md) · [聊天页面](frontend/src/Chat.tsx) |
| 登录、缓存、事务与接口调试 | [开发手册](docs/development.md) · [架构](docs/architecture.md) · [数据库](docs/database.md) |
| 模型调用和检索实验 | [Function Calling](docs/ai-06-function-calling.md) · [工具注册](docs/ai-07-tool-registry.md) · [RAG](docs/ai-13-rag.md) · [分块](docs/ai-14-chunking.md) |
| 验收及上线 | [测试场景](docs/test-cases.md) · [验收记录](docs/acceptance.md) · [生产编排](compose.prod.yaml) |
