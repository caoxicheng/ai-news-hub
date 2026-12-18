"""只访问服务端配置的模型与索引地址。"""

import json

import httpx

from app.ai.index import OLLAMA_MODEL, PATH, VECTOR
from app.core.config import Settings


class Clients:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self.settings = settings
        self.http = http
        self.collection = settings.qdrant_url.rstrip("/") + PATH

    async def embed(self, texts):
        response = await self.http.post(
            self.settings.ollama_url.rstrip("/") + "/api/embed",
            json={"model": OLLAMA_MODEL, "input": texts, "truncate": False},
            timeout=25,
        )
        vectors = response.raise_for_status().json()["embeddings"]
        if len(vectors) != len(texts) or any(len(v) != VECTOR["size"] for v in vectors):
            raise ValueError("向量维度不匹配")
        return vectors

    async def dense(self, query):
        (vector,) = await self.embed(
            [
                "Instruct: Given a search query, retrieve relevant Chinese news articles.\nQuery: "
                + query
            ]
        )
        response = await self.http.post(
            self.collection + "/points/query",
            json={"query": vector, "limit": 24, "with_payload": True},
            timeout=5,
        )
        return response.raise_for_status().json()["result"]["points"]

    async def complete(self, rules, payload, *, stream=False):
        cfg = self.settings
        if not cfg.strata_key:
            raise ValueError("模型未配置")
        body = {
            "model": cfg.strata_model,
            "temperature": 0,
            "reasoning_effort": "off",
            "messages": [
                {"role": "system", "content": rules},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
            "stream": stream,
            "max_tokens": 1200 if stream else 256,
        }
        headers = {"Authorization": "Bearer " + cfg.strata_key.get_secret_value()}
        async with self.http.stream(
            "POST",
            cfg.strata_url.rstrip("/") + "/chat/completions",
            headers=headers,
            json=body,
        ) as r:
            r.raise_for_status()
            if not stream:
                choice = json.loads(await r.aread())["choices"][0]
                if choice["finish_reason"] != "stop":
                    raise ValueError("规划未完成")
                yield choice["message"]["content"]
                return
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                choices = json.loads(data)["choices"]
                if not choices:
                    continue
                choice = choices[0]
                if text := choice["delta"].get("content"):
                    yield text
                if choice.get("finish_reason") == "stop":
                    return
            raise ValueError("生成中断")
