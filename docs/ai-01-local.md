# AI 新闻 Agent 第一课 · 一次本地模型调用

[示例脚本](../backend/scripts/ask_news.py)使用虚构新闻，独立于 FastAPI、MySQL 和 Redis。目标是能从一条 Python 调用解释请求发往哪里、模型看见哪些内容、如何判断回答是否完整。

## 运行

启动 Strata 并加载模型，在项目根目录运行下列命令。

```sh
cd "backend"
uv run --locked python -m scripts.ask_news
```

脚本优先读取当前进程的 STRATA_API_KEY，缺少时在终端隐藏输入。使用本机 Strata 的服务密钥。不要把它放进源码、命令参数、截图或聊天记录。脚本不会加载项目 .env。示例地址和模型 ID 对应本次运行的 Strata。如端口变化，先检查 Strata 服务面板和脚本中的 BASE_URL。

## 读代码的顺序

1. 先看 ask_news。BASE_URL 指向本机的 /v1，SDK 追加 /chat/completions。model 选择已加载的模型。脚本显式关闭代理、重定向和自动重试。
2. 看 messages。system 描述回答规则，user 同时提供原文和问题。改变 question 不会改变 NEWS。本课每个请求都从头构造消息，没有历史对话。
3. 看 main。命令行用 asyncio.run 启动异步函数。将来在异步 FastAPI 路由里直接 await 服务函数。当前脚本每次创建并关闭客户端，长期运行的服务可在应用生命周期内复用。
4. 先检查 choices 和 finish_reason，再读 message.content。usage 由服务返回，是可选字段。输入量包含问题之外的系统指令、新闻和模板开销。耗时包含客户端连接、服务等待及生成时间。

## 对照实验

在 backend 目录运行。每组只改变一个因素，先预测结果，再记录回答、结束原因和用量。

| 命令 | 观察点 |
|---|---|
| `uv run --locked python -m scripts.ask_news` | 摘要有没有保留周五、晚上十点和三十个座位 |
| `uv run --locked python -m scripts.ask_news "图书馆的门票多少钱？"` | 原文没有票价，模型会不会编造数字 |
| `uv run --locked python -m scripts.ask_news --max-tokens 8` | HTTP 请求可以成功，但回答被截断。检查 length |
| `uv run --locked python -m scripts.ask_news --temperature 0.8` | 同一个命令运行三次，比较措辞和事实是否稳定 |

本机一次基线记录为输入 86、输出 22、合计 108 个 Token。限制到 8 个输出 Token 后，输入仍为 86，输出为 8，结束原因为 length。不同模型、模板或服务配置可能产生不同计数。reasoning_effort 的 off 值是本机 Strata 的扩展，切换服务时应核对支持情况。

## 失败排查

- 连接失败时核对 Strata 是否启动、模型是否加载、端口是否匹配。可用 `curl --noproxy "*" "http://127.0.0.1:18500/health"` 查看本机服务状态。
- 401 时核对 Strata 服务密钥。健康检查成功不代表推理接口已认证。
- 超时时先确认服务是否在排队。客户端停止等待不能说明服务已经停止推理。
- 正常结束仍可能有事实错误。验证新闻中的人名、数字和时间，不要把 stop 当成正确性证明。

参考 [OpenAI Python SDK](https://github.com/openai/openai-python) 和 [Chat Completions 参数](https://platform.openai.com/docs/api-reference/chat/create)。本例在本机 Strata 上验证。
