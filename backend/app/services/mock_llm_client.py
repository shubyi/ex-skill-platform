"""Deterministic mock for SiliconFlowClient — used when LLM_MOCK=true so the
whole memory pipeline (extraction, embedding, rerank) runs offline without API
keys. Keep the public surface identical to SiliconFlowClient so callers can
swap via llm_factory.get_llm_client() with no code changes.

Determinism notes:
- chat_completion: shape-aware. If the prompt contains a JSON schema hint
  (entity / event / preference / relationship / summary extraction), we emit a
  schema-shaped fake response derived from the input text; otherwise we echo a
  short canned reply. This is enough to exercise pipeline glue end-to-end.
- create_embeddings: SHA256-seeded pseudo-floats, length = settings dimension,
  values in [-1, 1]. Same input → same vector, so dedupe / cosine logic works.
- rerank: token-overlap score between query and each document.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
from typing import Any, AsyncIterator

from app.core.config import get_settings


def _hash_floats(text: str, dim: int) -> list[float]:
    """SHA256-seeded deterministic pseudo-embedding."""
    out: list[float] = []
    counter = 0
    while len(out) < dim:
        h = hashlib.sha256(f"{text}|{counter}".encode("utf-8")).digest()
        # 8 floats per 32-byte digest (4 bytes each → unpack as int32 → scale)
        for i in range(0, 32, 4):
            (raw,) = struct.unpack(">i", h[i : i + 4])
            out.append(max(-1.0, min(1.0, raw / 2_147_483_648.0)))
            if len(out) >= dim:
                break
        counter += 1
    # L2 normalize so cosine ≈ dot product behaves
    norm = sum(v * v for v in out) ** 0.5 or 1.0
    return [v / norm for v in out]


def _detect_schema(prompt: str) -> str | None:
    p = prompt or ""
    if '"entities"' in p and "entity_type" in p:
        return "entities"
    if '"events"' in p or ("key_events" in p and "significance" in p) or "事件标题" in p:
        return "events"
    if '"preferences"' in p or "polarity" in p or "我喜欢" in p:
        return "preferences"
    if '"relationships"' in p or ("from_entity" in p and "to_entity" in p) or "relation_type" in p:
        return "relationships"
    if "summary" in p and ("current_topic" in p or "mentioned_entities" in p):
        return "session_summary"
    if "persona" in p and "memory" in p and "layer0_hard_rules" in p:
        return "profile"
    return None


_SOURCE_BLOCK_RE = re.compile(r"\[(\d+)\]\s*([^\[]+)")
_HEAD_RE = re.compile(r"[一-鿿\w]{2,12}")


def _names_from(text: str, limit: int = 5) -> list[str]:
    seen: list[str] = []
    for m in _HEAD_RE.findall(text or ""):
        if m not in seen:
            seen.append(m)
        if len(seen) >= limit:
            break
    return seen


def _mock_entities(prompt: str) -> dict:
    blocks = _SOURCE_BLOCK_RE.findall(prompt) or [("0", prompt[:200])]
    entities: list[dict] = []
    for idx_str, text in blocks[:6]:
        for name in _names_from(text, 2):
            entities.append(
                {
                    "entity_type": "person",
                    "canonical_name": name,
                    "aliases": [],
                    "confidence": 70,
                    "summary": f"mock entity {name}",
                    "chunk_indices": [int(idx_str)],
                }
            )
    return {"entities": entities[:8]}


def _mock_events(prompt: str) -> dict:
    blocks = _SOURCE_BLOCK_RE.findall(prompt) or [("0", prompt[:200])]
    return {
        "events": [
            {
                "title": f"事件 {i+1}",
                "summary": (text[:80] or "mock summary"),
                "significance": "mock significance",
                "participants": _names_from(text, 2),
                "time_start": None,
                "time_end": None,
            }
            for i, (_, text) in enumerate(blocks[:3])
        ]
    }


def _mock_preferences(prompt: str) -> dict:
    blocks = _SOURCE_BLOCK_RE.findall(prompt) or [("0", prompt[:200])]
    out: list[dict] = []
    for idx_str, text in blocks[:5]:
        if "喜欢" in text or "讨厌" in text or "like" in text.lower():
            polarity = "like" if ("喜欢" in text or "like" in text.lower()) else "dislike"
            target = (_names_from(text, 1) or ["mock"])[0]
            out.append(
                {
                    "subject": "user",
                    "polarity": polarity,
                    "target": target,
                    "strength": 60,
                    "evidence_chunk_indices": [int(idx_str)],
                }
            )
    return {"preferences": out}


def _mock_relationships(prompt: str) -> dict:
    blocks = _SOURCE_BLOCK_RE.findall(prompt) or [("0", prompt[:200])]
    out: list[dict] = []
    for idx_str, text in blocks[:5]:
        names = _names_from(text, 2)
        if len(names) >= 2:
            out.append(
                {
                    "from_entity": names[0],
                    "to_entity": names[1],
                    "relation_type": "knows",
                    "strength": 50,
                    "evidence_chunk_indices": [int(idx_str)],
                }
            )
    return {"relationships": out}


def _mock_session_summary(prompt: str) -> dict:
    return {
        "summary": "mock summary of the conversation so far.",
        "current_topic": "mock-topic",
        "mentioned_entities": _names_from(prompt, 3),
        "unresolved_intents": [],
        "emotions": ["neutral"],
    }


def _mock_profile() -> dict:
    return {
        "persona": {
            "layer0_hard_rules": ["mock baseline rule"],
            "identity": {"display_name": "mock", "race_or_role": "mock-role"},
            "speaking_style": {"tone": "mock", "habits": [], "examples": []},
            "emotional_patterns": {"default_mood": "calm", "triggers": [], "expression": ""},
            "relationship_behavior": {"with_user": "neutral", "with_others": []},
            "forbidden": [],
        },
        "memory": {
            "timeline": [],
            "key_events": [{"title": "mock event", "summary": "mock", "significance": "mock"}],
            "common_experiences": [],
            "places": [],
            "inside_jokes": [],
            "conflict_patterns": [],
            "sweet_moments": [],
            "missing_evidence": [],
        },
    }


def _build_chat_response(messages: list[dict]) -> str:
    user_prompt = ""
    for m in reversed(messages or []):
        if m.get("role") == "user":
            user_prompt = m.get("content") or ""
            break
    schema = _detect_schema(user_prompt)
    if schema == "entities":
        return json.dumps(_mock_entities(user_prompt), ensure_ascii=False)
    if schema == "events":
        return json.dumps(_mock_events(user_prompt), ensure_ascii=False)
    if schema == "preferences":
        return json.dumps(_mock_preferences(user_prompt), ensure_ascii=False)
    if schema == "relationships":
        return json.dumps(_mock_relationships(user_prompt), ensure_ascii=False)
    if schema == "session_summary":
        return json.dumps(_mock_session_summary(user_prompt), ensure_ascii=False)
    if schema == "profile":
        return json.dumps(_mock_profile(), ensure_ascii=False)
    # Free-form: return a short canned reply that's stable for snapshot tests.
    head = (user_prompt or "").strip().splitlines()[0][:120] if user_prompt else ""
    return f"[mock] {head}".strip()


class MockLLMClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    async def chat_completion(
        self, messages: list[dict], model: str | None = None, **options: Any
    ) -> dict:
        content = _build_chat_response(messages)
        return {
            "id": "mock-chat",
            "model": model or "mock",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": len(content), "total_tokens": len(content)},
        }

    async def chat_completion_stream(
        self, messages: list[dict], model: str | None = None, **options: Any
    ) -> AsyncIterator[str]:
        content = _build_chat_response(messages)
        # Stream in ~16-char chunks to mimic real streaming, but no awaiting.
        for i in range(0, len(content), 16):
            yield content[i : i + 16]

    async def create_embeddings(
        self,
        inputs: list[str] | str,
        model: str | None = None,
        dimensions: int | None = None,
    ) -> dict:
        if isinstance(inputs, str):
            inputs = [inputs]
        dim = dimensions or self.settings.siliconflow_embedding_dimensions or 1024
        return {
            "model": model or "mock",
            "data": [
                {"index": i, "embedding": _hash_floats(text or "", dim)}
                for i, text in enumerate(inputs)
            ],
            "usage": {"prompt_tokens": 0, "total_tokens": 0},
        }

    async def rerank(
        self,
        query: str,
        documents: list[str],
        model: str | None = None,
        top_n: int | None = None,
        **options: Any,
    ) -> dict:
        # Tokenize CJK char-by-char and ASCII as words. Python's \w matches
        # CJK in Unicode mode by default, so we use re.ASCII to keep \w
        # ASCII-only and let the [一-鿿] alternative pull each Chinese
        # character out individually.
        token_re = re.compile(r"[一-鿿]|[a-z0-9_]+", re.IGNORECASE)
        q_tokens = set(token_re.findall((query or "").lower()))
        results = []
        for idx, doc in enumerate(documents or []):
            d_tokens = set(token_re.findall((doc or "").lower()))
            overlap = len(q_tokens & d_tokens)
            denom = max(1, min(len(q_tokens), len(d_tokens)))
            results.append({"index": idx, "relevance_score": min(1.0, overlap / denom)})
        results.sort(key=lambda r: r["relevance_score"], reverse=True)
        if top_n:
            results = results[:top_n]
        return {"model": model or "mock", "results": results}
