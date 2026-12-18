# 第十四课 · 文本分块与检索优化

沿用[第十三课](ai-13-rag.md)的回答生成与引用检查。实验只在内存里检索一篇[虚构长文](../backend/scripts/river_report.md)，每次运行重新向量化，不读写新闻数据库。已有 400 篇新闻的正文只有 133 至 195 个字符，暂时适合整篇传给生成模型。

## 复现一次边界错误

在 backend 目录执行。检索需要本机 Ollama 和 qwen3-embedding:0.6b。加 --answer 才需要 Strata 和密钥。每次都比较三种策略，--method 只选择用于展示和生成的那一组。

```sh
uv run --locked python -m scripts.chunk_news --method fixed --show --answer
uv run --locked python -m scripts.chunk_news --method fixed --top 2 --show --answer
uv run --locked python -m scripts.chunk_news --method overlap --show
uv run --locked python -m scripts.chunk_news --method paragraph --show --answer
```

默认问题询问夜间巡护用红外相机的单价和首批数量。文长 1810 字符。默认窗口 264 是特意挑选的边界案例，便于观察一句话被切断的影响。原文中的 90 元是年度维护费，不能当作采购价。

| 策略 | 块数 | 编码字符数 | 首个命中区间 | 首块有完整证据 |
| --- | ---: | ---: | --- | --- |
| 固定窗口 | 7 | 1810 | [1320, 1584) | 否 |
| 重叠 48 字符 | 9 | 2194 | [1512, 1776) | 是 |
| 优先按段落 | 9 | 1810 | [1452, 1630) | 是 |

这些区间从 0 开始，包含左端，不包含右端。回答中的位置从 1 开始方便人阅读。固定窗口第二名恰好是相邻块 [1584, 1810)，合并后可以引用完整原句。换一个问题，第二名未必相邻。

## 对照代码

打开 [chunk_news.py](../backend/scripts/chunk_news.py)。split 按 Python 字符切片，保留 start、end、text。固定窗口每次前进 size，重叠窗口前进 size 减 overlap。段落模式在窗口内寻找最后一个空行，无法找到时按长度切开。字符数与模型的 token 数不同。

search 只对问题加查询指令，每块分别生成一个向量。merge 按原始位置排序，从原文重新切出相邻或相交区间的并集，不拼接不连续原文。多篇新闻一起检索时应先按文章 ID 分组。sources 将区间转换为来源，生成端核对每段引文是否确实存在于对应区间。

完整证据检查只用于评估默认问题。它在排序结束后运行，未将答案提供给向量检索或生成模型。对照实验只覆盖一个问题，无法直接证明哪种策略普遍最优。

## 换一个问题试试

```sh
uv run --locked python -m scripts.chunk_news --size 320 --overlap 32 --top 2 --show
uv run --locked python -m scripts.chunk_news "第三次修改地图时，居民可以怎样标记水鸟的位置？" --show --answer
uv run --locked python -m pytest -q "tests/test_chunk_news.py"
```

先看召回原文是否包含完整事实，再比较回答与引文。调参时固定问题集，每次只改一个变量。记录证据命中率、送给模型的字符数、重复内容和耗时。真实项目中可以优先保留短文，长文按段落切分，对过长段落使用适量重叠，跨边界问题可按需补相邻段。
