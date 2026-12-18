# AI 新闻 Agent 第五课 · 流式输出与 SSE

在 backend 目录执行以下命令。第一条使用第一课的完整响应，第二条对同一个问题流式展示，第三条故意限制输出。需要启动本地 Strata。

```sh
uv run --locked python -m scripts.ask_news "分两点说明图书馆的开放时间和座位有什么变化。"
uv run --locked python -m scripts.stream_news
uv run --locked python -m scripts.stream_news --max-tokens 8
```

## 追踪一段文字

1. [ask_news.py](../backend/scripts/ask_news.py) 提供共用的客户端配置和新闻消息。普通调用等待完整回答，再取 message.content。
2. [stream_news.py](../backend/scripts/stream_news.py) 使用 stream=True。await 得到流对象，接下来的 async for 按需等待下一条事件。此时模型仍可能在生成。
3. SDK 将 SSE 事件解码成 chunk。读取 choices[0].delta.content 时，先跳过没有候选项的事件。只有角色信息的片段也可能没有文字。保留空格和换行，否则连续拼接时会破坏排版。
4. stream_news 用 yield 交出新增文字，暂停到调用方索取下一段。display 消费这个异步生成器，使用 end="" 避免额外换行，flush=True 让终端立即展示。

下面是省略元数据后的 SSE 示例。相邻事件之间有空行，冒号开头的行是注释。

```text
: keep-alive

data: {"choices":[{"delta":{"role":"assistant"},"finish_reason":null}]}

data: {"choices":[{"delta":{"content":"周五"},"finish_reason":null}]}

data: {"choices":[{"delta":{"content":"起"},"finish_reason":"stop"}]}

data: [DONE]

```

读者看到“周五起”。同一事件可以同时带文字和结束原因，因此先交付文字，再检查 finish_reason。这里的 [DONE] 是接口约定的流结束标记。脚本依据 stop 判断回答是否完整，连接关闭或只有 [DONE] 都不足以确认生成成功。

## 读懂耗时

本机一次运行，首段文字 1.346 秒，完整回答 1.851 秒，共 30 个非空文本片段。读者提前约 0.505 秒开始阅读。计时从创建客户端前开始，包含建立连接与服务端等待。首个非空文本到达时间接近用户感知的等待时间，无法据此精确推算模型生成首个 token 的时间。一个片段也可能包含多个 token。

## 中断与重试

对照[第四课](ai-04-retry.md)。读者已经看到“开放时间变化”时若自动从头重发，界面可能出现两份开头。本课关闭自动重试，截断和断流都会提示未完成并以非零状态退出。按 Ctrl+C 可以取消。async with 负责关闭响应流和客户端，aclosing 还覆盖消费方提前离开的路径。

运行离线测试可观察角色事件、空候选、正常结束、截断、中途报错和提前退出。测试用 HTTP 模拟传输把 SSE 交给真实 SDK 解码。

```sh
uv run --locked python -m pytest -q "tests/test_stream_news.py"
```

## 练习

把上面示例中第三个事件的 stop 改成 length。推演终端会显示什么，以及能否把它当作完整回答保存。再想想，如果要保存完整回答，可以在消费方用列表收集每段文字，等异步迭代正常结束后调用 `"".join(parts)`。不要把保存操作放进 finally，因为异常和取消也会进入该分支。

本课覆盖 Strata 至 Python 的流式链路。浏览器端还需要独立的后端接口和前端消费逻辑。参考 [SSE 事件格式](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events#event_stream_format) 与 [SDK 流式调用](https://github.com/openai/openai-python#streaming-responses)。
