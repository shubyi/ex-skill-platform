"""Xiaomi MiMo API client.

OpenAI-compatible. Used as the vision provider when chat messages include
image attachments. Endpoint: https://api.mimo-v2.com/v1
Auth: Authorization: Bearer <api_key>

Streaming + standard messages array work identically to OpenAI. For vision,
each user message's `content` is an array of:
  [
    {"type": "text", "text": "..."},
    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}}
  ]
"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from app.core.config import get_settings


class MimoClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        s = get_settings()
        self.api_key = api_key if api_key is not None else s.mimo_api_key
        self.base_url = (base_url or s.mimo_api_base).rstrip("/")
        self.timeout = s.siliconflow_timeout_seconds  # reuse same timeout knob

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def chat_completion(
        self,
        messages: list[dict],
        model: str,
        **options: Any,
    ) -> dict:
        payload = {"model": model, "messages": messages, **options}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    async def chat_completion_stream(
        self,
        messages: list[dict],
        model: str,
        **options: Any,
    ) -> AsyncIterator[str]:
        payload = {"model": model, "messages": messages, "stream": True, **options}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as response:
                response.raise_for_status()
                async for raw_line in response.aiter_lines():
                    if not raw_line or raw_line.startswith(":"):
                        continue
                    data = raw_line[5:].strip() if raw_line.startswith("data:") else raw_line.strip()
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
