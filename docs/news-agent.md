# 新闻问答

登录后进入 /chat。首问可以试“哪篇旧手机观察候鸟的报道提到了144条建议？”，然后追问“他们第二阶段还会做什么？”。点引文可回到新闻详情。历史面板支持续聊与删除。

## 请求经过哪些模块

- [Chat.tsx](../frontend/src/Chat.tsx) 通过 [api.ts](../frontend/src/api.ts) 发送带访问令牌的 POST 请求。只在令牌过期且响应尚未开始时刷新重试。
- [chats.py](../backend/app/api/chats.py) 校验登录、用户归属、限流和会话版本，读取最近三轮。推理前释放数据库连接。新问题不传 chat_id，续聊传十进制字符串 chat_id 和服务端返回的 turns。
- [agent.py](../backend/app/ai/agent.py) 先处理能力介绍、日期时间与简单四则运算，其他情况让模型把追问改写为独立问题，每轮只允许一次工具选择。全站热点按浏览量、最新按发布时间直接列出三条。主题搜索使用标题和导语向量、全文 BM25、RRF、数字匹配重排。检索范围为最近 1000 条可见新闻，每篇送入模型的正文上限 1500 字符。
- [client.py](../backend/app/ai/client.py) 访问 Strata、Ollama 和 Qdrant。每个问题只发送给后端配置的服务，模型输入包含最近三轮问答与引用，请使用可信私网地址。基础常识由本地模型解释并标明来源类型。无密钥时保留规则工具和新闻原文检索。日期时间按浏览器提供的当前 UTC 偏移计算，默认北京时间。向量服务不可用时继续使用关键词召回。
- [evidence.py](../backend/app/ai/evidence.py) 校验引用序号、逐字引文和数字。引文命中无法证明推断一定正确，重要信息应查看原文。每个通过校验的要点通过 SSE 单独发出。
- SSE 依次传送 status、point、done，失败时发送 error。收到 done 才表示完整问答已经落库。并发续聊通过 turns 条件更新避免互相覆盖。断开恰逢提交时可通过历史记录核对。当前展示最近 50 个会话和每个会话最近 50 轮。引文作为历史快照保存，新闻下架后原链接可能不可用。

## 部署与验证

后端在 backend 目录运行。已有本地服务时无需重建集合。迁移命令为 uv run --locked alembic upgrade head。检查本机模型、Redis、MySQL 和 Qdrant 后，按项目 README 启动前后端。

- uv run --locked python -m app.ai.sync 默认只预览。明确计划写入时添加 --apply，按标题和导语哈希、频道和模型增量写入，集合缺失时会创建。不删除下架点，查询时按 MySQL 可见性及哈希过滤。
- uv run --locked python -m tests.mysql_chat 使用本地真实模型和 MySQL 外层回滚事务，模拟身份并跳过限流。模型输出有随机性，依赖默认模拟新闻。
- 生产 Compose 可通过 --profile ai 启用内网 Qdrant。在独立生产配置中设置 AI_NEWS_STRATA_URL、AI_NEWS_STRATA_MODEL、AI_NEWS_STRATA_KEY、AI_NEWS_OLLAMA_URL 和 AI_NEWS_QDRANT_URL。容器内 127.0.0.1 只指向自身，需替换为可达的可信模型服务，Strata 地址包含 /v1。不要发布模型或向量库端口。后端镜像内使用 .venv/bin/python -m app.ai.sync 预览。上线顺序为迁移、依赖就绪、索引同步、后端和 H5。Nginx 对问答流关闭缓冲。
