# AI 新闻 Agent 第二课 · 让模型按约定分析新闻

沿用[第一课](ai-01-local.md)的本地 Strata 服务。进入 backend 目录，运行下列命令。终端提示时输入本地模型服务密钥，输入不会回显。使用虚构材料即可。

```sh
uv run --locked python -m scripts.analyze_news --compare
uv run --locked python -m scripts.analyze_news --news "北河市交通局预计明年春季开通两条公交线路，具体日期尚未确定。"
uv run --locked python -m scripts.analyze_news --max-tokens 8
```

## 先读两段系统提示词

打开 [analyze_news.py](../backend/scripts/analyze_news.py)，对照 BASIC 与 STRUCTURED。加 --compare 发出两次独立请求，新闻、问题、模型、采样温度和输出上限保持一致，只有系统指令发生变化。默认仅发结构化请求。

- BASIC 只给编辑身份。本机一次输出自行选了“本地民生”，摘要丢失了周五、晚上十点和三十个座位。
- STRUCTURED 指明原文范围、要保留的信息、四个字段及分类集合。分类来自项目的 [TOPICS](../backend/scripts/news_topics.py)，这节不连接数据库。
- 本课只通过文字描述输出格式。模型仍可能返回 Markdown、漏字段或写出不存在的分类。程序遇到无效输出会报错，不会自动猜测或入库。

## 再读数据校验

1. analyze 检查候选、结束原因和文本。将输出预算降到 8，观察 length 如何阻止后续解析。
2. NewsAnalysis.model_validate_json 解析 JSON 并检查字段、类型、长度、分类和关键词去重。可以把它类比为前端收到网络数据后先做运行时校验。
3. parse_analysis 要求关键词和证据是原文连续片段。它只能说明这些文字出现过，无法证明摘要的每个判断都有充分依据。

## 从失败案例修订提示词

原文为“星桥市研究院发布人工智能模型，可识别湿地中的二十种鸟类，计划下月启动试点。”

第一版只要求保留时间和数字，摘要写成了“下月启动试点”。第二版要求保留计划、预计、可能等限定词，并示范“拟下月试点”。复测时模型保留了“拟”。另一条公交新闻也保留了“预计”和“具体日期未定”。这是有限样本上的观察。

练习时先选一条未出现在示例里的新闻，列出必须保留的事实和禁止推断的内容，再比较输出。比如“松屿队可能在周日恢复训练，教练表示比赛日期尚未确定”。检查是否把训练日期混成了比赛日期。

## 离线复验

```sh
uv run --locked python -m pytest -q tests/test_analyze_news.py
```

[测试用例](../backend/tests/test_analyze_news.py)不连接模型。可以尝试将一个合法样本的摘要改成与原文矛盾的说法，保持证据原样，观察哪些错误现有校验仍然无法识别。
