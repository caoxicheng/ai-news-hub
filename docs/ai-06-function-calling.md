# AI 新闻 Agent 第六课 · Function Calling

在 backend 目录运行。需要本地 Strata 服务，查询时还需要已导入模拟新闻的 Compose MySQL。脚本只查询公开新闻，不写入数据，不使用登录凭证。

```sh
uv run --locked python -m scripts.tool_news --trace
uv run --locked python -m scripts.tool_news --trace "今天最热门的三条科技新闻是什么？"
uv run --locked python -m scripts.tool_news --trace "你好，你能帮我做什么？"
```

观察三次调用的差别。第一条默认不限日期。第二条只查上海时区今天发布的新闻，种子日期固定，可能返回空列表。第三条通常直接回答。模型每次做出的选择可能不同，重点对照 trace 中的参数与问题是否一致。

## 从问题到数据库

沿着 [tool_news.py](../backend/scripts/tool_news.py) 中的 answer 阅读。

1. 第一次请求带 system、user 和 tools。工具说明包含名称、用途和由 HotNewsArgs 导出的参数 Schema。模型能看到这份说明，无法直接访问 Python 函数或数据库。tool_choice 设为 auto，允许模型直接回答。
2. 模型若请求工具，检查 finish_reason、调用数量、类型、ID 和函数名。function.arguments 是 JSON 字符串。用 model_validate_json 检查频道、日期范围和 1 至 5 的整数条数，额外字段也会被拒绝。
3. Python 只调用白名单中的 get_hot_news。hot_query 复用 [public_news](../backend/app/repositories/news.py) 的已发布、频道启用条件，先筛选再按累计浏览量倒序、新闻 ID 倒序取前 N 条。今天的含义是今天发布，浏览量仍是累计值。查询使用上海本地零点对应的 UTC 时间作为左边界，次日零点为不包含的右边界。
4. 空列表由程序直接说明。非空时，将模型的调用请求和实际查询结果追加到历史。第二次请求关闭工具，只生成最终回答。标题是数据，工具结果仅提供查询条件、标题和浏览量。

## 第二次请求为什么需要两条新消息

以下省略最前面的 system 和 user，示例只查询一条。

```json
[
  {
    "role": "assistant",
    "tool_calls": [{
      "id": "call_01",
      "type": "function",
      "function": {
        "name": "get_hot_news",
        "arguments": "{\"category\":\"科技\",\"period\":\"all\",\"limit\":1}"
      }
    }]
  },
  {
    "role": "tool",
    "tool_call_id": "call_01",
    "content": "{\"query\":{\"category\":\"科技\",\"period\":\"all\",\"limit\":1},\"items\":[{\"title\":\"示例标题\",\"view_count\":123}]}"
  }
]
```

assistant 记录模型提出的调用，tool 记录应用执行的结果。tool_call_id 对应具体调用，即使同一函数被请求多次，也能区分每一份结果。可对照 [Function Calling 文档](https://developers.openai.com/api/docs/guides/function-calling)。

## 边界练习

运行 `uv run --locked python -m pytest -q "tests/test_tool_news.py"`。重点看 test_round_trip 和 test_invalid_call_never_queries。尝试推演下面三种情况。

- 模型把 limit 写成字符串 "3"。严格模式拒绝它，数据库调用次数为零。
- 模型把“今天”理解成 all。参数格式合法，程序仍会查询。对照 trace 能发现这个语义错误。
- 模型正确查询后，在最终回答中改错浏览量。可直接用工具结果渲染排行榜，让模型只负责写简短导语。

本节保留单次工具调用，最多两次模型请求。没有增加聊天接口、流式工具参数拼接或自动重试。后续支持多步任务时再引入有次数限制的循环。
