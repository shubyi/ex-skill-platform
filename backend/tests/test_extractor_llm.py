"""Verify the extractor_chat wrapper routes correctly: respects the
configured provider, falls back to SiliconFlow on missing/erroring
providers, and threads model selection through the configured chain."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.extractor_llm import extractor_chat


def _settings(provider: str, model: str = "", siliconflow_model: str = "GLM-4.7"):
    return SimpleNamespace(
        extractor_provider=provider,
        extractor_model=model,
        siliconflow_extractor_model=siliconflow_model,
    )


@pytest.mark.asyncio
async def test_siliconflow_provider_uses_fallback_directly():
    """provider=siliconflow → no registry hop, calls fallback_client directly."""
    fallback = MagicMock()
    fallback.chat_completion = AsyncMock(return_value={"ok": "sf"})

    out = await extractor_chat(
        _settings("siliconflow"),
        fallback,
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.0,
    )
    assert out == {"ok": "sf"}
    # Defaulted model came from siliconflow_extractor_model fallback.
    assert fallback.chat_completion.await_args.kwargs["model"] == "GLM-4.7"


@pytest.mark.asyncio
async def test_explicit_model_arg_wins_over_settings():
    fallback = MagicMock()
    fallback.chat_completion = AsyncMock(return_value={"ok": "sf"})

    await extractor_chat(
        _settings("siliconflow", model="settings-model"),
        fallback,
        messages=[{"role": "user", "content": "hi"}],
        model="explicit-model",
    )
    assert fallback.chat_completion.await_args.kwargs["model"] == "explicit-model"


@pytest.mark.asyncio
async def test_extractor_model_from_settings_used_when_set():
    fallback = MagicMock()
    fallback.chat_completion = AsyncMock(return_value={"ok": "sf"})

    await extractor_chat(
        _settings("siliconflow", model="custom-glm"),
        fallback,
        messages=[{"role": "user", "content": "hi"}],
    )
    assert fallback.chat_completion.await_args.kwargs["model"] == "custom-glm"


@pytest.mark.asyncio
async def test_unconfigured_provider_falls_back_to_siliconflow():
    """provider=mimo with no API key → fall back, don't raise."""
    fallback = MagicMock()
    fallback.chat_completion = AsyncMock(return_value={"ok": "fallback"})

    fake_provider = MagicMock()
    fake_provider.configured = False

    with patch("app.services.extractor_llm.get_registry") as gr:
        gr.return_value.get.return_value = fake_provider
        out = await extractor_chat(
            _settings("mimo"),
            fallback,
            messages=[{"role": "user", "content": "hi"}],
        )
    assert out == {"ok": "fallback"}
    fallback.chat_completion.assert_awaited_once()


@pytest.mark.asyncio
async def test_provider_error_falls_back_to_siliconflow():
    """Provider call raises (network / 5xx) → fall back, don't raise."""
    fallback = MagicMock()
    fallback.chat_completion = AsyncMock(return_value={"ok": "fallback"})

    fake_provider = MagicMock()
    fake_provider.configured = True
    fake_provider.supports = MagicMock(return_value=True)
    fake_provider.chat_completion = AsyncMock(side_effect=RuntimeError("boom"))

    with patch("app.services.extractor_llm.get_registry") as gr:
        gr.return_value.get.return_value = fake_provider
        out = await extractor_chat(
            _settings("mimo"),
            fallback,
            messages=[{"role": "user", "content": "hi"}],
        )
    assert out == {"ok": "fallback"}
    fake_provider.chat_completion.assert_awaited_once()
    fallback.chat_completion.assert_awaited_once()


@pytest.mark.asyncio
async def test_configured_provider_is_used_when_available():
    """Happy path: extractor_provider=mimo, mimo is configured → uses mimo."""
    fallback = MagicMock()
    fallback.chat_completion = AsyncMock()

    fake_provider = MagicMock()
    fake_provider.configured = True
    fake_provider.supports = MagicMock(return_value=True)
    fake_provider.chat_completion = AsyncMock(return_value={"ok": "mimo"})

    with patch("app.services.extractor_llm.get_registry") as gr:
        gr.return_value.get.return_value = fake_provider
        out = await extractor_chat(
            _settings("mimo", model="mimo-v2.5-pro"),
            fallback,
            messages=[{"role": "user", "content": "hi"}],
            temperature=0.0,
        )
    assert out == {"ok": "mimo"}
    # Fallback should NOT have been called when the provider succeeded.
    fallback.chat_completion.assert_not_called()
    # Verify model was threaded through.
    assert fake_provider.chat_completion.await_args.kwargs["model"] == "mimo-v2.5-pro"


@pytest.mark.asyncio
async def test_provider_without_chat_support_falls_back():
    fallback = MagicMock()
    fallback.chat_completion = AsyncMock(return_value={"ok": "fallback"})

    fake_provider = MagicMock()
    fake_provider.configured = True
    fake_provider.supports = MagicMock(return_value=False)  # no chat capability

    with patch("app.services.extractor_llm.get_registry") as gr:
        gr.return_value.get.return_value = fake_provider
        out = await extractor_chat(
            _settings("mimo"),
            fallback,
            messages=[{"role": "user", "content": "hi"}],
        )
    assert out == {"ok": "fallback"}
