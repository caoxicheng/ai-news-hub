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

    def request(self, messages, *, timeout=60, **options):
        cfg = self.settings
        if not cfg.strata_key:
            raise ValueError("模型未配置")
        body = {
            "model": cfg.strata_model,
            "messages": messages,
            "temperature": 0,
            "reasoning_effort": "off",
            "max_tokens": 800,
            **options,
        }
        headers = {"Authorization": "Bearer " + cfg.strata_key.get_secret_value()}
        url = cfg.strata_url.rstrip("/") + "/chat/completions"
        return self.http.stream(
            "POST", url, headers=headers, json=body, timeout=timeout
        )

    async def chat(self, messages, tools):
        options = {"tools": tools, "tool_choice": "auto"} if tools else {}
        async with self.request(messages, stream=False, **options) as response:
            response.raise_for_status()
            choice = json.loads(await response.aread())["choices"][0]
        message = choice["message"]
        if message.get("refusal") or choice["finish_reason"] != (
            "tool_calls" if message.get("tool_calls") else "stop"
        ):
            raise ValueError("模型未完成回答")
        return message

    async def complete(self, rules, payload, *, stream=True):
        messages = [
            {"role": "system", "content": rules},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        async with self.request(
            messages,
            response_format={"type": "json_object"},
            stream=stream,
            max_tokens=1200,
        ) as r:
            r.raise_for_status()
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
