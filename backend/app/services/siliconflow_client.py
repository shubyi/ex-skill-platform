import json
from typing import Any, AsyncIterator

import httpx

from app.core.config import get_settings


class SiliconFlowClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.siliconflow_api_base.rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {self.settings.siliconflow_api_key}",
            "Content-Type": "application/json",
        }

    async def chat_completion(self, messages: list[dict], model: str | None = None, **options) -> dict:
        payload = {
            "model": model or self.settings.siliconflow_chat_model,
            "messages": messages,
            **options,
        }
        async with httpx.AsyncClient(timeout=self.settings.siliconflow_timeout_seconds) as client:
            response = await client.post(f"{self.base_url}/chat/completions", headers=self.headers, json=payload)
            response.raise_for_status()
            return response.json()

    async def chat_completion_stream(
        self,
        messages: list[dict],
        model: str | None = None,
        **options,
    ) -> AsyncIterator[str]:
        """Yield content deltas from a streaming chat completion."""
        payload = {
            "model": model or self.settings.siliconflow_chat_model,
            "messages": messages,
            "stream": True,
            **options,
        }
        async with httpx.AsyncClient(timeout=self.settings.siliconflow_timeout_seconds) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self.headers,
                json=payload,
            ) as response:
                response.raise_for_status()
                async for raw_line in response.aiter_lines():
                    if not raw_line:
                        continue
                    if raw_line.startswith(":"):
                        continue
                    if raw_line.startswith("data:"):
                        data = raw_line[5:].strip()
                    else:
                        data = raw_line.strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if content:
                        yield content

    async def create_embeddings(
        self,
        inputs: list[str] | str,
        model: str | None = None,
        dimensions: int | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "model": model or self.settings.siliconflow_embedding_model,
            "input": inputs,
            "encoding_format": "float",
        }
        dimensions = dimensions or self.settings.siliconflow_embedding_dimensions
        if dimensions:
            payload["dimensions"] = dimensions
        async with httpx.AsyncClient(timeout=self.settings.siliconflow_timeout_seconds) as client:
            response = await client.post(f"{self.base_url}/embeddings", headers=self.headers, json=payload)
            response.raise_for_status()
            return response.json()

    async def rerank(
        self,
        query: str,
        documents: list[str],
        model: str | None = None,
        top_n: int | None = None,
        **options,
    ) -> dict:
        payload = {
            "model": model or self.settings.siliconflow_rerank_model,
            "query": query,
            "documents": documents,
            "top_n": top_n or self.settings.siliconflow_rerank_top_n,
            "return_documents": False,
            **options,
        }
        async with httpx.AsyncClient(timeout=self.settings.siliconflow_timeout_seconds) as client:
            response = await client.post(f"{self.base_url}/rerank", headers=self.headers, json=payload)
            response.raise_for_status()
            return response.json()
