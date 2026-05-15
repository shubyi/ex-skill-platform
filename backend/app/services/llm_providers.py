"""Pluggable LLM provider registry.

Each provider is an OpenAI-compatible HTTP endpoint (`/v1/chat/completions`,
`/v1/embeddings`, `/v1/audio/speech`, etc.) parameterized by base URL + API
key. Providers are looked up by short name; admins switch the active
provider per task (chat / vision / tts / embedding / rerank) via runtime
settings.

Adding a new provider = one entry in `_BUILTIN_PROVIDERS`. No code changes
in callers.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, AsyncIterator

import httpx

from app.core.config import get_settings


@dataclass
class ProviderConfig:
    name: str
    label: str
    base_url: str
    api_key_setting: str  # name of attribute on Settings holding the API key
    supports: set[str]  # subset of {"chat","embedding","rerank","tts","stream"}
    user_agent_setting: str | None = None  # optional Settings attr for UA


# Registry of known providers. The api_key field references a Settings attr,
# so admins set keys via env (never via DB).
_BUILTIN_PROVIDERS: list[ProviderConfig] = [
    ProviderConfig(
        name="siliconflow",
        label="SiliconFlow",
        base_url="https://api.siliconflow.cn/v1",
        api_key_setting="siliconflow_api_key",
        supports={"chat", "stream", "embedding", "rerank"},
    ),
    ProviderConfig(
        name="mimo",
        label="小米 MiMo",
        # tp-xxx token-plan keys: https://token-plan-cn.xiaomimimo.com/v1
        # sk-xxx pay-as-you-go keys: https://api.xiaomimimo.com/v1
        # User picks via MIMO_API_BASE env var.
        base_url="https://token-plan-cn.xiaomimimo.com/v1",
        api_key_setting="mimo_api_key",
        user_agent_setting="mimo_user_agent",
        supports={"chat", "stream", "tts"},
    ),
    ProviderConfig(
        name="openai",
        label="OpenAI",
        base_url="https://api.openai.com/v1",
        api_key_setting="openai_api_key",
        supports={"chat", "stream", "embedding", "tts"},
    ),
    ProviderConfig(
        name="anthropic_compat",
        label="Anthropic (OpenAI 兼容)",
        base_url="https://api.anthropic.com/v1",
        api_key_setting="anthropic_api_key",
        supports={"chat", "stream"},
    ),
]


class LLMProvider:
    """A configured OpenAI-compatible client. Constructed via the Registry."""

    def __init__(
        self,
        cfg: ProviderConfig,
        api_key: str,
        base_url: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        self.cfg = cfg
        self.name = cfg.name
        self.api_key = api_key
        self.base_url = (base_url or cfg.base_url).rstrip("/")
        self.user_agent = user_agent or None
        self._timeout = get_settings().siliconflow_timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def supports(self, capability: str) -> bool:
        return capability in self.cfg.supports

    def _headers(self) -> dict[str, str]:
        # Send both header styles. OpenAI requires Bearer; MiMo accepts both
        # but sometimes only honors `api-key`. Sending both is safe.
        h = {
            "Authorization": f"Bearer {self.api_key}",
            "api-key": self.api_key,
            "Content-Type": "application/json",
        }
        if self.user_agent:
            h["User-Agent"] = self.user_agent
        return h

    # ───────── chat ─────────

    async def chat_completion(self, messages: list[dict], model: str, **opts: Any) -> dict:
        payload = {"model": model, "messages": messages, **opts}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    async def chat_completion_stream(
        self, messages: list[dict], model: str, **opts: Any
    ) -> AsyncIterator[str]:
        payload = {"model": model, "messages": messages, "stream": True, **opts}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as response:
                response.raise_for_status()
                async for raw in response.aiter_lines():
                    if not raw or raw.startswith(":"):
                        continue
                    data = raw[5:].strip() if raw.startswith("data:") else raw.strip()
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

    # ───────── tts ─────────

    async def tts(
        self,
        text: str,
        model: str,
        voice: str = "default",
        response_format: str = "mp3",
        speed: float = 1.0,
        reference_audio_b64: str | None = None,
        extra: dict | None = None,
    ) -> bytes:
        """Synthesize speech.

        For OpenAI-style providers we'd POST /audio/speech, but **MiMo routes
        TTS through /chat/completions** with model=`mimo-v2.5-tts*` and an
        `audio` field. We use that path universally; if the provider doesn't
        support it the call will simply fail and the caller can choose to
        ignore TTS for that provider.

        Voice clone (`mimo-v2.5-tts-voiceclone`): pass the *raw* audio sample
        as base64 in the `voice` field.
        Preset voices (`mimo-v2.5-tts`, `mimo-v2-tts`): pass voice id like
        `mimo_default` / `冰糖` / `茉莉` / `default_zh` / `default_en` …

        Returns raw audio bytes (decoded from response base64).
        """
        # If a reference audio is supplied, use it as the voice; else use the
        # preset id.
        voice_value = reference_audio_b64 if reference_audio_b64 else voice
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                # MiMo TTS spec: an assistant message carries the text to speak.
                {"role": "assistant", "content": text}
            ],
            "audio": {
                "format": response_format,
                "voice": voice_value,
            },
        }
        if extra:
            payload.update(extra)
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        try:
            audio_b64 = data["choices"][0]["message"]["audio"]["data"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"TTS response missing audio.data: {data}") from exc
        return base64.b64decode(audio_b64)


class ProviderRegistry:
    """Lazy-instantiate one LLMProvider per known name; reuse across calls."""

    def __init__(self) -> None:
        self._cache: dict[str, LLMProvider] = {}

    def get(self, name: str) -> LLMProvider | None:
        if name in self._cache:
            return self._cache[name]
        cfg = next((c for c in _BUILTIN_PROVIDERS if c.name == name), None)
        if cfg is None:
            return None
        settings = get_settings()
        api_key = getattr(settings, cfg.api_key_setting, "") or ""
        # Allow per-provider base URL override via env: e.g. SILICONFLOW_API_BASE
        base_url_attr = cfg.api_key_setting.replace("_api_key", "_api_base")
        base_url = getattr(settings, base_url_attr, None) or cfg.base_url
        user_agent = (
            getattr(settings, cfg.user_agent_setting, None)
            if cfg.user_agent_setting
            else None
        )
        provider = LLMProvider(
            cfg, api_key=api_key, base_url=base_url, user_agent=user_agent
        )
        self._cache[name] = provider
        return provider

    def list_available(self) -> list[dict]:
        """List all known providers + which ones have a key configured."""
        out = []
        for cfg in _BUILTIN_PROVIDERS:
            p = self.get(cfg.name)
            out.append(
                {
                    "name": cfg.name,
                    "label": cfg.label,
                    "base_url": (p.base_url if p else cfg.base_url),
                    "configured": bool(p and p.configured),
                    "supports": sorted(cfg.supports),
                }
            )
        return out


# Singleton accessor — cheap to instantiate and stateless besides the cache.
_registry: ProviderRegistry | None = None


def get_registry() -> ProviderRegistry:
    global _registry
    if _registry is None:
        _registry = ProviderRegistry()
    return _registry


def reset_registry() -> None:
    """Bust the cache when env / settings change."""
    global _registry
    _registry = None
