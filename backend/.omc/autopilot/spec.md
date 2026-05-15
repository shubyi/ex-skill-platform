# Autopilot Spec — Hybrid Memory Architecture (Option D)

## Goal
Land a "STM + LTM + Knowledge Graph + Vector Retrieval" hybrid memory system on top of the existing chunk-only RAG. All LLM calls switchable to mock for offline tests.

## Stack constraints
- FastAPI + SQLAlchemy 2 async + asyncpg + python-arango + redis
- Schema via `metadata.create_all()` in `scripts/init_db.py` + ALTER-in-lifespan pattern in `main.py`
- Tests: pytest-asyncio
- LLM client: SiliconFlowClient (chat / embeddings / rerank). Replace with `get_llm_client()` factory; `LLM_MOCK=true` swaps in `MockLLMClient`.

## Data model deltas (Postgres)
- **MemoryEvent** — id, character_id, title, summary, time_start, time_end, participants JSONB, significance, source_chunk_ids JSONB, salience_score, embedding_status, arango_vector_key, status, meta
- **UserPreference** — id, character_id, subject (`user`|`character`), polarity (`like`|`dislike`|`prefer`|`avoid`), target, target_entity_id, strength, evidence_chunk_ids JSONB, embedding_status, arango_vector_key
- **Relationship** — id, character_id, from_entity_id, to_entity_id, relation_type, strength, evidence_chunk_ids JSONB, last_seen_at
- **Entity ext** — `summary`, `embedding_status`, `last_seen_at`, `arango_vector_key`
- **Conversation ext** — `summary_struct` JSONB

## Data model deltas (Arango)
- New vertex collections: `memory_events_vectors`, `preferences_vectors`, `entities_vectors` (each with cosine vector index)
- Reuse existing edge collections (`associated_with`, `mentioned_in`, `recalls`)

## Pipeline
```
upload → SourceFragment → MemoryChunk (existing)
       → embed chunks (existing)
       → extract_entities (existing, +summary +embedding)
       → build_events (NEW: cluster + LLM summarize per cluster)
       → extract_preferences (NEW)
       → extract_relationships (NEW)
       → generate_profile (existing, now consuming events)
```

## Online flow
- `chat_service.retrieve_context` → parallel vector search over chunks/events/preferences/entities + entity name match + 1-hop graph expand → merge+rerank → structured payload
- `prompt_builder` → slot-based assembly: persona | recent | session_summary | working_memory | events | preferences | entities | evidence
- `_summarize_if_needed` → outputs JSON to `Conversation.summary_struct` (current_topic / mentioned_entities / unresolved_intents / emotions)
- `WorkingMemoryService` (Redis) → per-conversation hash, TTL 1800s
- `MemoryPromotionService` → conversation milestone hook → candidate scoring → dedupe → promote to LTM

## Mock strategy (Option C — test-only injection, no production refactor)
- `MockLLMClient` mirrors `SiliconFlowClient` interface
- chat_completion: deterministic JSON for known schemas (event / entity / preference / relationship / summary), echo for free-form
- create_embeddings: SHA256-hashed pseudo-embedding mapped to `siliconflow_embedding_dimensions` floats in [-1, 1]
- rerank: length-of-overlap scoring (deterministic, no API)
- Tests use `monkeypatch.setattr(siliconflow_client, "SiliconFlowClient", MockLLMClient)` via a pytest fixture in `conftest.py`. Production callsites unchanged.

## Out of scope (this autopilot run)
- Frontend changes
- Alembic migrations (use create_all + ALTER-in-lifespan)
- Production-grade clustering (use simple time+similarity heuristic)
- Re-embedding pre-existing chunks (only new code paths embed)
