# Autopilot Impl Plan — Hybrid Memory Architecture

Execution batches (within each batch, work is parallelizable; between batches, sequential):

## Batch 1 — Foundation (P0)
- [T1] Mock LLM: `mock_llm_client.py`, `llm_factory.py`, `LLM_MOCK` setting, refactor 5 callsites
- [T2] Schema: `models/memory.py` (new); extend `Entity` in `extras.py`; extend `Conversation` in `core.py`; export from `models/__init__.py`; ALTER stmts in `main.py` lifespan
- [T3] Arango: extend `ArangoGraphService` with new vertex collections + helpers + per-collection vector indexes

## Batch 2 — Extraction services (P1)
- [T6] Fix Entity bug + add `summary`/embedding upsert
- [T4] `event_build_service.py` (cluster + summarize)
- [T5] `preference_extraction_service.py` + `relationship_extraction_service.py`

## Batch 3 — Retrieval & prompt (P2)
- [T7] Refactor `retrieve_context` → multi-source
- [T8] `prompt_builder.py` → slot assembly; wire into `_build_messages`

## Batch 4 — STM + Promotion (P3, P4)
- [T9] Structured session summary (JSON output) + `working_memory_service.py` (Redis)
- [T10] `memory_promotion_service.py` + chat_service hook

## Batch 5 — Surfaces (P5)
- [T11] `routes_events.py` / `routes_preferences.py` / `routes_relationships.py`
- [T12] Extend `routes_jobs.py` orchestrator

## Batch 6 — Tests (P6)
- [T13] pytest cases with `LLM_MOCK=true`

## Risk register
- Arango not running locally → all services that need it must short-circuit gracefully (existing `try/except` patterns preserve this)
- Postgres not running → tests will use `LLM_MOCK=true` + transient sqlite fallback if needed
- New ALTER stmts must be idempotent (`ADD COLUMN IF NOT EXISTS`)

## Verification
- `pytest tests/ -x -v` with `LLM_MOCK=true PYTHONDONTWRITEBYTECODE=1`
- `python -c "import app.main"` to verify import graph
