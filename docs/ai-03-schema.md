# AI 新闻 Agent 第三课 · 结构化输出与 JSON Schema

沿用[第二课](ai-02-prompt.md)的新闻和提示词。这次只改请求的 `response_format`，观察服务端和应用各自能检查什么。以下命令在 `backend` 目录运行。

## 1. 先看合同，再看数据

```sh
uv run --locked python -m scripts.analyze_news --schema
```

这条命令离线执行。找到 `properties.keywords`，对照下面两段内容。

```json
["云湾市图书馆", "晚上十点", "自习座位"]
```

```json
{
  "type": "array",
  "items": {"type": "string"},
  "minItems": 3,
  "maxItems": 3,
  "uniqueItems": true
}
```

第一段是某次回答里的字段值。第二段是这个字段的规则，省略了展示用的 title。上下限同时设成 3 表示恰好三个元素。换成三个相同的词，数量仍然合格，去重规则会失败。

回到最外层，`properties` 描述各字段，`required` 指定哪些字段必须出现，`additionalProperties: false` 拒绝未声明字段。只写 properties 时，空对象也可能通过。分类的 `enum` 来自项目的八个频道，摘要的 `maxLength` 限制字符数，和控制整段生成预算的 `max_tokens` 是两个独立限制。

## 2. 控制变量做实验

```sh
uv run --locked python -m scripts.analyze_news --format prompt
uv run --locked python -m scripts.analyze_news --format json_object
uv run --locked python -m scripts.analyze_news --format json_schema
```

本机 Strata 启动后逐条执行，按提示输入密钥。每条只调用一次模型。第二课的 `--compare` 仍然是额外请求一次自由文本回答。

| 模式 | 客户端发送的格式要求 | 观察重点 |
| --- | --- | --- |
| prompt（默认） | 仅系统提示词 | 即使模型遵守要求，服务端也没有收到独立的格式参数 |
| json_object | 指定 JSON 对象 | `{"summary": "图书馆延时开放"}` 也是合法对象，但缺三个字段 |
| json_schema | 发送完整 Schema 和 strict 标记 | 服务端能否执行约束，取决于实际实现 |

本机一次实验中，三次都归类为“社会”，关键词和摘要也相同。这能说明该样例通过了检查，无法据此判断服务是否拒绝违规结果。

### 反例实验

在独立测试请求中把 `response_format.json_schema.schema` 换成以下内容，保留 `strict: true`，要求模型输出 `{"x":1}`。

```json
{"type":"object", "required":["x"], "maxProperties":0}
```

对象必须有 x，同时最多只能有零个字段。没有任何对象能同时满足这两条规则。本机 Strata 仍成功返回了 `{"x":1}`。当前安装的 Strata 在生成前补充提示，生成后做校验。其自带 Python 缺少可选的 jsonschema 包，校验退化为检查顶层 JSON 对象。在项目虚拟环境安装包不会改变独立服务的运行环境。更换服务后要重新验证，单次报错也不足以证明所有关键字都受支持。

## 3. 顺着一次调用读代码

1. [NewsAnalysis](../backend/scripts/analyze_news.py) 用 Pydantic 声明字段。`model_json_schema()` 导出规则字典。Python 自定义校验函数不会自动翻译为 Schema，因此通过 `json_schema_extra` 显式导出 enum 和 uniqueItems。这些额外描述本身也不会在 Python 中执行，仍保留本地校验器。
2. `response_format()` 包装规则。[ask_news](../backend/scripts/ask_news.py) 发送请求。SDK 收到的 `message.content` 仍是字符串。
3. `analyze()` 先检查候选回答、结束原因和文本。`parse_analysis()` 调用 `model_validate_json()` 将字符串校验为 Python 对象，再回到新闻原文查找关键词和证据。只有全部通过后才用 `model_dump_json()` 打印数据。

## 4. 练习一下失败边界

在 backend 目录运行 `uv run --locked python`，依次执行以下语句。

```python
from scripts.analyze_news import NewsAnalysis, parse_analysis
from scripts.ask_news import NEWS

raw = '{"summary":"图书馆免费开放","keywords":["图书馆","周五","座位"],"category":"社会","evidence":"免费开放"}'
print(NewsAnalysis.model_validate_json(raw))
parse_analysis(raw, NEWS)
```

第一行调用成功，第二行抛出“原文中找不到这段证据”。再试一次。

```python
print(parse_analysis(raw.replace('"免费开放"', '"新增三十个自习座位"'), NEWS))
```

这次证据确实出现在原文中，摘要仍写着“免费开放”。这说明逐字匹配只能证明引文存在。判断引文是否支持摘要还需要事实核对，尤其要关注时间、数量、否定词和“预计”等限定词。
