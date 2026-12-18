# AI 新闻 Agent 第九课 · 对话历史与 Redis 短期记忆

沿用[第八课](ai-08-react.md)的本地模型和开发库。进入 backend 目录，确保 Strata、MySQL 和 Redis 正在运行。在同一个终端依次执行以下命令。变量只用于复用本次实验的随机会话 ID。

```sh
chat_id="$(uv run --locked python -c 'from uuid import uuid4; print(uuid4())')"
uv run --locked python -m scripts.chat_news --session "$chat_id" --trace "列出科技频道不限日期最热门的三条新闻，按排名写出标题、ID 和浏览量。"
uv run --locked python -m scripts.chat_news --session "$chat_id" --trace "详细介绍第二条，读完正文概括两个要点。"
uv run --locked python -m scripts.chat_news --trace "详细介绍第二条。"
```

每条命令都是新的 Python 进程。前两次共用一个会话，第三次省略 --session 后会自动创建新会话。每次输出的 UUID 也可以手动传入下次命令。练习仅使用模拟新闻，不要输入敏感内容。

## 谁记住了第二条

1. [news_registry.py](../backend/scripts/news_registry.py) 记录本轮工具实际返回的 ID，以及其中属于搜索或热榜的 ID。
2. [chat_news.py](../backend/scripts/chat_news.py) 的 Memory.append 按回答中明确标注的 ID 出现顺序建立 ranking。只有全部列表 ID 都出现且每个仅出现一次才接受。多余、缺失、重复或空列表都会使本轮索引为空。普通追问没有新列表，保留对上一列表的引用。
3. 本地样例中展示顺序为 10026、10023、10048。已核实 ID 的集合用于检查来源，不能按数值排序来决定第二条。程序取 ranking[1]，得到 10023。
4. 单个序号追问会重新核对公开可见性并读取 MySQL 正文，然后将“第二条”替换为“这篇新闻”，交给模型总结。这样即使原排行榜已经变动，用户仍能查看之前看到的文章。找不到对应列表或新闻已不可读时直接给出提示。
5. 其他问题沿用原 Agent 循环。Memory.messages 将历史按 user、assistant 成对还原。每次创建新的 RunState，只恢复近期工具核实过的 ID，不恢复已尝试操作和调用预算。

## Redis 里有什么

键名为 `ai:lesson:chat:v1:<UUID去掉连字符>`，类型为 String，值是一份 JSON 文档。只保留最近四轮完整问答、核实过的 ID 和列表索引。不另存工具原始正文、密钥或模型内部状态。用户输入和最终回复以明文保留，可能包含新闻摘录。

可以在同一个终端查看本次实验的过期时间。

```sh
docker compose exec -T redis redis-cli TTL "ai:lesson:chat:v1:${chat_id//-/}"
```

每次成功保存时重设 1800 秒有效期。读取不会续期。模型生成期间不锁住 Redis。Lua 脚本在写入时比较原值，如果另一个请求已更新会话或原会话已经过期，就拒绝用旧历史覆盖新状态。

## 为什么限制历史长度

模型当前请求的上下文还要容纳系统提示词、工具描述、新问题、工具返回的正文以及输出。保存四轮是简单的滑动窗口，不能精确限制 token 数。通过按轮淘汰，避免保留孤立的半轮对话。当前实现没有长期记忆，列表离开窗口后需要重新查询。

本课使用简单的中文序号规则，主要覆盖“第二条”和“第 2 篇”这样的单项追问。多个列表、比较多个序号、复杂指代仍有歧义。UUID 仅用于本机学习，接入 H5 时应由服务端验证会话归属，并将会话绑定到登录用户或受控的游客身份。

## 离线练习

```sh
uv run --locked python -m pytest -q "tests/test_chat_news.py"
```

阅读 [test_whole_turn_window](../backend/tests/test_chat_news.py)，推演列表之后再完成四轮普通对话，为什么仍使用相同会话 ID 却无法再引用第二条。再对比 TTL 到期时丢失的内容。
