# 第十二课 · 用 Qdrant 检索 400 篇模拟新闻

上一课在 Python 中遍历 80 个选题。本课以 MySQL 中每篇已发布、所属频道启用的新闻作为检索单位。每个选题有多个报道角度，所以同一主题可能占据多个排名。

## 为什么选 Qdrant

| 方案 | 适合的场景 | 对本项目的影响 |
| --- | --- | --- |
| [Chroma](https://docs.trychroma.com/docs/overview/getting-started) | 快速搭建本地原型 | 可嵌入应用，适合先体验检索 |
| [pgvector](https://github.com/pgvector/pgvector) | 在 PostgreSQL 内检索向量 | 当前项目用 MySQL，选择它还要引入 PostgreSQL |
| [Milvus](https://milvus.io/docs/install_standalone-docker-compose.md) | 需要评估更大规模部署 | 常规 Standalone Compose 涉及更多服务 |
| [Qdrant](https://qdrant.tech/documentation/quickstart/) | 独立向量服务，支持按元数据筛选 | 一个容器即可练习，现有 Python HTTP 客户端能直接访问 |

400 篇新闻用内存扫描也能完成检索。这里练习分离文档入库和在线查询。MySQL 继续决定文章能否展示，Redis 保存会话，Qdrant 提供语义候选，Ollama 在本机负责向量化。

## 先看数据结构

- Collection 为 news_qwen3_06b_v1，使用 Qwen3 Embedding 0.6B 的 1024 维向量和 Cosine。
- Point ID 直接使用 MySQL 新闻 ID。一篇新闻一个点，更新同一 ID 会覆盖对应向量。
- Payload 仅含 category_id、模型名和编码文本的 SHA-256。标题和正文留在 MySQL，向量也应按源数据的敏感程度保护。
- 编码文本为标题加正文首段，本地 400 篇中有 45 篇没有摘要。文档不加检索指令，问题才加。

## 本地实验

项目根目录执行。Qdrant 放在可选的 ai profile 中，只启动该服务不会重启已有 MySQL 和 Redis。数据保存在独立卷中。管理接口仅映射至本机，不应直接暴露到公网。

```sh
docker compose up -d qdrant
curl -fsS "http://127.0.0.1:6333/readyz"
```

进入 backend 目录。第一条只读 MySQL。第二条会建立缺失的集合并批量更新索引。已建立索引时可以直接从 status 开始。

```sh
uv run --locked python -m scripts.vector_news index
uv run --locked python -m scripts.vector_news index --apply
uv run --locked python -m scripts.vector_news status
uv run --locked python -m scripts.vector_news search "把闲置的移动设备改造为野生动物监测工具" --top 3
uv run --locked python -m scripts.vector_news search "用电子设备帮助读者借书" --category 101 --top 3
```

打开 [本机控制台](http://127.0.0.1:6333/dashboard)，查看 Collections 和向量点的 payload。集合中的点计数与底层图索引统计是两个指标，小集合可能直接扫描。

## 顺着代码走一遍

读 [vector_news.py](../backend/scripts/vector_news.py)。index 每批取 32 个 ID，先核对已存的元数据，只把新增或变化的新闻送给 Ollama。用 [upsert](https://api.qdrant.tech/api-reference/points/upsert-points) 按 ID 写入并等待本批完成。中断后可以重跑，已经完成且未变化的点会被跳过。

search 只编码当前问题。用 [Query Points](https://api.qdrant.tech/api-reference/search/query-points) 查询相近 ID，指定频道时先过滤再取候选。程序用 MySQL 批量复核可见性、频道和文本摘要值，按原始相似度顺序返回结果。失效记录太多时继续取下一页。这里没有最低分阈值，找到最近邻也可能与用户意图无关。

## 核对基准与边界

对同一批 400 篇新闻做 Python 余弦精确扫描，查询“把闲置的移动设备改造为野生动物监测工具”前五个 ID 为 10016、10047、10023、10040、10009。它们是同一个选题的五篇报道。在本项目里，文章 ID 去重无法解决选题重复。

当前使用手动增量更新。下架、删除或改稿的旧向量不会自动清理，查询时会过滤。更换模型权重或编码策略时应新建版本化集合并全量重算。不要把 400 条样本的耗时当成生产规模的性能结论。
