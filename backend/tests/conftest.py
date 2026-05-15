"""Shared test fixtures.

Mock-LLM injection (Option C):
- We don't refactor production code; we monkeypatch SiliconFlowClient → MockLLMClient
  at the consumer's import namespace so each service sees the mock instead.
- Use the `mock_llm` fixture in any test that exercises pipeline code paths.
"""
from __future__ import annotations

import importlib
import os

import pytest

# Service modules that do `from app.services.siliconflow_client import SiliconFlowClient`.
# When adding new pipeline services, append the dotted path here.
_SF_CONSUMERS: tuple[str, ...] = (
    "app.services.character_build_service",
    "app.services.character_profile_service",
    "app.services.entity_extraction_service",
    "app.services.correction_service",
    "app.services.chat_service",
    "app.services.event_build_service",
    "app.services.preference_extraction_service",
    "app.services.relationship_extraction_service",
    "app.services.memory_promotion_service",
)


@pytest.fixture
def mock_llm(monkeypatch):
    """Swap SiliconFlowClient → MockLLMClient inside every consumer module.

    Yields the MockLLMClient class so tests can build their own instances if
    they want to assert on calls. By default, services that lazily construct
    SiliconFlowClient() in their __init__ will get a MockLLMClient instance.
    """
    from app.services.mock_llm_client import MockLLMClient

    for mod_path in _SF_CONSUMERS:
        try:
            mod = importlib.import_module(mod_path)
        except ImportError:
            # Service may not exist yet (we add them in stages).
            continue
        if hasattr(mod, "SiliconFlowClient"):
            monkeypatch.setattr(mod, "SiliconFlowClient", MockLLMClient)
    # Also flip a settings flag so any future code can branch on it explicitly.
    os.environ.setdefault("LLM_MOCK", "true")
    yield MockLLMClient
