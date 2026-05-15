"""Provider-aware wrapper for the structured-extraction LLM call.

Extraction (entity / event / preference / relationship / promotion / profile)
is a "structured task" — strict JSON output, low temperature. The default
route is SiliconFlow's GLM-4.7 (cheap, fast, good at JSON) but admins can
switch to mimo / openai / anthropic_compat / etc via runtime_settings:

    extractor_provider = "mimo"
    extractor_model    = "mimo-v2.5-pro"

If the configured provider is missing an API key or fails the call, we
silently fall back to the SiliconFlow client passed in by the caller — so
admins can flip the provider live and a misconfiguration won't crash the
build pipeline.

Per-task provider pinning: profile / entity / relationship generation
trips mimo's safety filter on emotional couple-chat evidence ("想死"/"分手"/
"求婚"/"心碎"). Each task carries its own *_provider config that callers
pass to extractor_chat as `provider=` to override the global default. The
hot path (event summary, preference extraction, promotion judge) stays on
the configured extractor_provider so users get to keep mimo as the free
default for everything that mimo handles fine.
"""
from __future__ import annotations

from typing import Any

from app.services.llm_providers import get_registry


async def extractor_chat(
    settings,
    fallback_client,
    messages: list[dict],
    *,
    provider: str | None = None,
    model_override: str | None = None,
    **opts: Any,
) -> dict:
    """Run a chat_completion via the configured extractor provider.

    Args:
        settings: a Settings (or effective_settings) instance.
        fallback_client: a SiliconFlowClient (or compatible) used when the
            configured provider is unconfigured / errors. This preserves the
            existing default behavior + lets MockLLMClient flow through tests.
        messages: OpenAI-style chat messages.
        provider: when set, bypasses `settings.extractor_provider` for this
            call. Used by tasks like profile generation where mimo's safety
            filter rejects emotional couple-chat content; the caller pins
            siliconflow as a more permissive route.
        model_override: when set, bypasses `settings.extractor_model` for
            this call. Pair with `provider` so the override and model match.
        **opts: passed through to chat_completion (temperature, top_p,
            response_format, etc.). `model` if present (legacy callers)
            overrides the configured extractor_model.
    """
    configured_provider = getattr(settings, "extractor_provider", "siliconflow") or "siliconflow"
    provider_name = provider or configured_provider
    # When the caller explicitly overrides the provider (e.g. profile pinned
    # to siliconflow even though extractor_provider=mimo), don't inherit
    # `extractor_model` — that's the model name on the *original* provider
    # and won't exist on the override target. Fall straight through to the
    # provider-default (siliconflow_extractor_model).
    if provider and provider != configured_provider:
        model = (
            model_override
            or opts.pop("model", None)
            or getattr(settings, "siliconflow_extractor_model", None)
        )
    else:
        model = (
            model_override
            or opts.pop("model", None)
            or getattr(settings, "extractor_model", "")
            or getattr(settings, "siliconflow_extractor_model", None)
        )

    # Same provider as the legacy direct path — skip the registry hop.
    if provider_name == "siliconflow":
        return await fallback_client.chat_completion(messages=messages, model=model, **opts)

    provider = get_registry().get(provider_name)
    if provider is None or not provider.configured or not provider.supports("chat"):
        return await fallback_client.chat_completion(messages=messages, model=model, **opts)
    try:
        return await provider.chat_completion(messages, model=model, **opts)
    except Exception:
        # Provider errored (network / 5xx / quota) — fall back to siliconflow
        # so a misconfigured provider doesn't break the build pipeline.
        return await fallback_client.chat_completion(messages=messages, model=model, **opts)
