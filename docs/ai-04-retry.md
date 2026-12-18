# AI 新闻 Agent 第四课 · 异常处理与自动重试

沿用[第三课](ai-03-schema.md)的图书馆新闻。在 backend 目录做两次对照实验，只改变总尝试次数。

```sh
uv run --locked python -m scripts.analyze_news --format json_schema --max-tokens 8
uv run --locked python -m scripts.analyze_news --format json_schema --max-tokens 8 --attempts 3
```

第一条命令预期失败。第二条在本机打印“第 1/3 次失败”，随后以 384 个输出 token 的预算重发并通过校验。用 prompt 替换 json_schema 可以比较普通回答。预算是允许生成的上限，实际用量可能更小。

## 先识别原因，再决定下一次请求

打开 [analyze_news.py](../backend/scripts/analyze_news.py)。先读 request_analysis，它负责一次调用和校验。再读 analyze，它只在能采取具体恢复措施时继续。

| 观察到的信号 | 动作 | 原因 |
| --- | --- | --- |
| 连接异常、超时、408、429、500、502、503、504 | 通常先等 1 秒，再等 2 秒 | 给临时故障留出恢复时间 |
| 普通回答的 length，或 Strata 的 structured_output_failed 且消息含 finish_reason=length | 提高预算，重新生成整份回答 | 同样的短预算容易重复截断 |
| JSON 损坏、字段不合法、关键词或引文无法在原文找到 | 带上应用生成的纠错提示，重新分析同一新闻 | 告诉模型哪条规则没满足 |
| 认证失败、参数错误、拒答、内容过滤 | 立即停止 | 重发无法修正配置，也不应尝试绕过拒答 |

本机 Strata 在结构化模式下把截断包装成 HTTP 502。先看具体错误码和结束原因，再考虑通用 HTTP 策略。换服务时要重新核对错误格式。

## 读懂次数和时间

- 默认尝试一次。指定 `--attempts 3` 时，循环只处理前两次失败。最后一次直接返回或抛出异常。调用成功会立即 return。所有错误共用同一份次数预算。
- 第一课的 SDK 配置保留 `max_retries=0`，避免两层重试相乘。`--compare` 额外发一次自由文本请求，该请求单独执行且不重试。
- 输出截断后，下次预算为 `min(1024, max(384, max_tokens * 2))`。已有预算达到 1024 时直接停止。这个上限只约束自动扩容。
- 网络退避使用 `await asyncio.sleep(2 ** (attempt - 1))`。若服务给出 0 至 5 秒的整数 Retry-After，取它与退避时间的较大值。更长或无法解析的等待要求会终止本轮调用。
- 单次 SDK 超时配置为 60 秒。这里没有整轮截止时间。超时也无法证明服务端已经停止推理。接入在线接口时还要考虑总时限和并发。

## 离线复现

```sh
uv run --locked python -m pytest -q "tests/test_analyze_news.py" -k "feedback or backoff or rate_limit or stop_early or truncated"
```

在 [测试代码](../backend/tests/test_analyze_news.py) 中，side_effect 列表按顺序模拟每一次调用。测试替换了等待函数，可以直接核对等待秒数。试着推演第一次超时、第二次分类非法、第三次成功的情况。总共发三次请求，只等待一秒，第三次请求带上分类提示。

本课只重试新闻分析。以后 Agent 调用写入收藏或发送通知等工具时，需要先处理幂等性，避免超时后重复执行。重试也无法发现已通过所有校验的事实错误。
