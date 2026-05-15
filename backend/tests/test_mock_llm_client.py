"""Verify the MockLLMClient produces deterministic, schema-shaped responses
so tests can rely on it as a stand-in for SiliconFlowClient."""
from __future__ import annotations

import json

import pytest

from app.services.mock_llm_client import MockLLMClient


@pytest.mark.asyncio
async def test_embeddings_are_deterministic_and_dimensional():
    client = MockLLMClient()
    a = await client.create_embeddings("hello world")
    b = await client.create_embeddings("hello world")
    c = await client.create_embeddings("different text")
    vec_a = a["data"][0]["embedding"]
    vec_b = b["data"][0]["embedding"]
    vec_c = c["data"][0]["embedding"]
    assert vec_a == vec_b, "same input should produce same vector"
    assert vec_a != vec_c, "different inputs should produce different vectors"
    assert len(vec_a) == client.settings.siliconflow_embedding_dimensions
    # Should be roughly L2-normalised.
    norm = sum(v * v for v in vec_a) ** 0.5
    assert 0.95 < norm < 1.05


@pytest.mark.asyncio
async def test_chat_returns_entities_json_when_schema_hint_present():
    client = MockLLMClient()
    prompt = """
{"entities":[{"entity_type":"...","canonical_name":"...","aliases":[]}]}
[0] 张三和李四在咖啡馆见面
[1] 张三说他喜欢咖啡
""".strip()
    response = await client.chat_completion(
        messages=[{"role": "user", "content": prompt}]
    )
    content = response["choices"][0]["message"]["content"]
    data = json.loads(content)
    assert "entities" in data
    assert isinstance(data["entities"], list)


@pytest.mark.asyncio
async def test_chat_returns_events_json_for_event_schema():
    client = MockLLMClient()
    prompt = """
"events":[{"title":"事件标题","summary":"...","significance":"..."}]
[0] 周末他们一起去爬山
[1] 在山顶看到了日出
""".strip()
    response = await client.chat_completion(messages=[{"role": "user", "content": prompt}])
    data = json.loads(response["choices"][0]["message"]["content"])
    assert "events" in data
    assert isinstance(data["events"], list)
    if data["events"]:
        assert "title" in data["events"][0]


@pytest.mark.asyncio
async def test_chat_returns_preferences_for_polarity_schema():
    client = MockLLMClient()
    prompt = """
"preferences":[{"polarity":"like|dislike","target":"..."}]
[0] 我喜欢吃辣的
""".strip()
    response = await client.chat_completion(messages=[{"role": "user", "content": prompt}])
    data = json.loads(response["choices"][0]["message"]["content"])
    assert "preferences" in data


@pytest.mark.asyncio
async def test_chat_falls_back_to_canned_for_freeform():
    client = MockLLMClient()
    response = await client.chat_completion(
        messages=[{"role": "user", "content": "随便聊聊吧"}]
    )
    content = response["choices"][0]["message"]["content"]
    assert content.startswith("[mock]")


@pytest.mark.asyncio
async def test_rerank_returns_overlap_scores():
    client = MockLLMClient()
    response = await client.rerank(
        query="苹果香蕉",
        documents=["苹果是一种水果", "天气真好", "香蕉很好吃苹果也是"],
    )
    results = response["results"]
    assert len(results) == 3
    # Each result should have an index + relevance_score, sorted desc.
    scores = [r["relevance_score"] for r in results]
    assert scores == sorted(scores, reverse=True)
    # The third doc has both 苹果 and 香蕉, so it should outrank the others.
    assert results[0]["index"] == 2


@pytest.mark.asyncio
async def test_streaming_yields_full_content_in_chunks():
    client = MockLLMClient()
    chunks = []
    async for chunk in client.chat_completion_stream(
        messages=[{"role": "user", "content": "hi"}]
    ):
        chunks.append(chunk)
    full = "".join(chunks)
    assert full.startswith("[mock]")
