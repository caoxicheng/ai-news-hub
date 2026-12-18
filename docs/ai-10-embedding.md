# AI 新闻 Agent 第十课 · Embedding 文本向量化

在 backend 目录运行。脚本使用 [news_topics.py](../backend/scripts/news_topics.py) 的 8 个频道、80 个虚构选题，每个选题用一次。无需登录、MySQL 或 Redis。文本均在本机编码。

## 先观察一批向量

用 [BGE 中文小模型](https://huggingface.co/BAAI/bge-small-zh-v1.5) 的 [ONNX 量化版本](https://huggingface.co/Xenova/bge-small-zh-v1.5) 做第一组实验。uv 的 --with 只给本次运行提供推理依赖。首次使用 --download 允许获取缺失的分词器与权重，约 24.5 MB，校验 SHA-256 后放入 ~/.cache/ai-news-hub。缓存已就绪时可以省略此选项。

```sh
uv run --locked --with onnxruntime==1.23.2 --with tokenizers==0.22.1 python -m scripts.embed_news --download
uv run --locked --with onnxruntime==1.23.2 --with tokenizers==0.22.1 python -m scripts.embed_news --titles-only
uv run --locked --with onnxruntime==1.23.2 --with tokenizers==0.22.1 python -m scripts.embed_news "把闲置的移动设备改造为野生动物监测工具"
```

打开 [bge_local.py](../backend/scripts/bge_local.py)。问题带检索指令，候选文档保持原文。分词器将一批文本编码成 token ID，用 padding 补齐长度，attention_mask 区分有效位置和补齐位置。模型返回每个位置的向量，形状为 [批量大小, 序列长度, 512]。根据这款 BGE 的用法，取每段文本第一个位置 [CLS] 的向量。不同向量模型的汇聚方式可能不同。

[embed_news.py](../backend/scripts/embed_news.py) 将问题放在第 0 行，新闻放在后面 80 行，合计 81 × 512 个浮点数。默认仅展示问题前 8 维。加 --vector 会只编码问题并输出完整 JSON。rank 在比较前将每行归一化，再计算点积，按余弦相似度降序显示。

## 比较三个本地入口

macOS 的对照组需要 Swift 和系统简体中文句向量资源。

```sh
uv run --locked python -m scripts.embed_news --model apple --top 80
```

如果选择 [Ollama](https://ollama.com/download/mac)，启动应用后先下载 [Qwen3 Embedding 0.6B](https://ollama.com/library/qwen3-embedding:0.6b)。后两条命令使用本机 [POST /api/embed](https://docs.ollama.com/api/embed)，与 Strata 问答服务分别运行。

```sh
ollama pull qwen3-embedding:0.6b
uv run --locked python -m scripts.embed_news --model ollama
uv run --locked python -m scripts.embed_news --model ollama "把闲置的移动设备改造为野生动物监测工具"
```

切换模型要重新编码全部问题和文档。即便维度相同，不同模型的坐标系、输入约定和分数分布也可能不同。将来保存向量时应一并记录模型版本、文本构造方式和维度。

## 对照记录

默认问题为“帮我找一些利用废旧电子设备保护生态环境的新闻。”观察目标选题“旧手机变身候鸟观察相机”。本机一次实验结果如下。

| 模型与输入 | 目标排名 | 余弦相似度 |
| --- | ---: | ---: |
| Apple 简体中文，标题和导语 | 24 | 0.9770 |
| Apple 简体中文，仅标题 | 6 | 0.9574 |
| BGE，标题和导语 | 3 | 0.4434 |
| BGE，仅标题 | 2 | 0.4453 |
| BGE，标题和导语，改问闲置移动设备与野生动物监测 | 1 | 0.5440 |

这些记录只描述一个查询样例，不能据此判定模型总体优劣。余弦分数不能直接解释成命中概率。试着再找一个目标选题，固定问题和候选文本，比较它是否进入前 5 名。
