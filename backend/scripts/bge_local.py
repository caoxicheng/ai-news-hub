"""第十课的可选中文检索模型，权重校验通过后仅在 CPU 上推理。"""

import hashlib
from pathlib import Path
from urllib.request import urlopen

REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
CACHE = Path.home() / ".cache" / "ai-news-hub" / "bge-small-zh-v1.5" / REVISION
FILES = {
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    "onnx/model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
}
INSTRUCTION = "为这个句子生成表示以用于检索相关文章："


def read_asset(name: str, *, download: bool) -> bytes:
    path = CACHE / Path(name).name
    if path.is_file():
        data = path.read_bytes()
    elif download:
        url = (
            f"https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/{REVISION}/{name}"
        )
        with urlopen(url, timeout=90) as response:
            data = response.read(25_000_000)
    else:
        raise ValueError("缺少 BGE 文件，首次运行请加 --download")
    if hashlib.sha256(data).hexdigest() != FILES[name]:
        raise ValueError(f"模型文件校验失败：{name}")
    if not path.is_file():
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


def encode(texts: list[str], *, download: bool) -> list[list[float]]:
    try:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
    except ImportError as exc:
        raise ValueError(
            "请使用 uv run --locked --with onnxruntime==1.23.2 --with tokenizers==0.22.1 python -m scripts.embed_news"
        ) from exc
    tokenizer = Tokenizer.from_buffer(read_asset("tokenizer.json", download=download))
    tokenizer.enable_padding()
    session = ort.InferenceSession(
        read_asset("onnx/model_quantized.onnx", download=download),
        providers=["CPUExecutionProvider"],
    )

    def batch(lines):
        tokens = tokenizer.encode_batch(lines)
        if any(len(t.ids) > 512 for t in tokens):
            raise ValueError("BGE 输入超过 512 个 token，请缩短文本")
        inputs = {
            "input_ids": np.asarray([t.ids for t in tokens], dtype=np.int64),
            "attention_mask": np.asarray(
                [t.attention_mask for t in tokens], dtype=np.int64
            ),
            "token_type_ids": np.asarray([t.type_ids for t in tokens], dtype=np.int64),
        }
        hidden = session.run(
            None, {i.name: inputs[i.name] for i in session.get_inputs()}
        )[0]
        # 第一个位置是 [CLS]，取这一行作为整段文本的表示。
        return hidden[:, 0, :].tolist()

    vectors = batch([INSTRUCTION + texts[0]])
    for start in range(1, len(texts), 16):
        vectors.extend(batch(texts[start : start + 16]))
    return vectors
