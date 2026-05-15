"""End-to-end build orchestration for a character.

Wraps the 7 build stages with proper dependency-respecting concurrency:

  Stage 1 (sequential, IO-heavy):
    chunks  → embed

  Stage 2 (parallel, LLM-bound):
    entities  ─┐
    events     │   (each on its own AsyncSession; LLM batches inside
    preferences┘    each stage are also bounded by extract_concurrency)

  Stage 3 (sequential, depends on entities):
    relationships → profile

Also exposes `rechunk(character_id, wipe_ltm)` — wipe-and-rebuild used
when migrating to a new chunking strategy (e.g. switching from regex
splitter to format-aware chunker).
"""
from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

from sqlalchemy import delete

from app.db.postgres import AsyncSessionLocal
from app.models import (
    Entity,
    MemoryChunk,
    MemoryEvent,
    Relationship,
    UserPreference,
)
from app.services.arango_graph_service import ArangoGraphService
from app.services.character_build_service import CharacterBuildService
from app.services.character_profile_service import CharacterProfileService
from app.services.entity_extraction_service import EntityExtractionService
from app.services.event_build_service import EventBuildService
from app.services.preference_extraction_service import PreferenceExtractionService
from app.services.relationship_extraction_service import RelationshipExtractionService


async def _run_in_session(svc_class, method: str, *args, **kwargs):
    """Spin up a fresh AsyncSession, instantiate the service, and run a
    method. SQLAlchemy sessions aren't safe to share across asyncio tasks,
    so each parallel branch needs its own."""
    async with AsyncSessionLocal() as session:
        svc = svc_class(session)
        return await getattr(svc, method)(*args, **kwargs)


async def run_full_pipeline(character_id: str) -> dict[str, Any]:
    """Run all 7 build stages with stage-2 parallelism. Each stage's
    return shape is preserved so existing /jobs result consumers don't
    need updates."""
    stages: dict[str, Any] = {}

    # Stage 1 — sequential.
    stages["chunks"] = await _run_in_session(
        CharacterBuildService, "build_memory_chunks", character_id
    )
    stages["embed"] = await _run_in_session(
        CharacterBuildService, "embed_pending_chunks", character_id
    )

    # Stage 2 — parallel. entities / events / preferences are independent;
    # each runs on its own session so SQLAlchemy is happy.
    entities, events, preferences = await asyncio.gather(
        _run_in_session(EntityExtractionService, "extract", character_id),
        _run_in_session(EventBuildService, "build_events", character_id),
        _run_in_session(PreferenceExtractionService, "extract", character_id),
        return_exceptions=True,
    )
    stages["entities"] = _coerce(entities)
    stages["events"] = _coerce(events)
    stages["preferences"] = _coerce(preferences)

    # Stage 3 — sequential (relationships need entities populated).
    stages["relationships"] = await _run_in_session(
        RelationshipExtractionService, "extract", character_id
    )
    stages["profile"] = await _run_in_session(
        CharacterProfileService, "generate_profile", character_id
    )
    return stages


def _coerce(result: Any) -> Any:
    """Surface gather errors as dicts so the job result stays JSON-serializable."""
    if isinstance(result, Exception):
        return {"error": f"{type(result).__name__}: {str(result)[:200]}"}
    return result


async def wipe_character_memory(
    character_id: str,
    wipe_ltm: bool = True,
) -> dict[str, Any]:
    """Delete chunks (and optionally LTM) for a character, plus the
    Arango mirror. Persona / memory / version snapshots are kept — those
    are additive history, not derived from chunks.
    """
    char_uuid = UUID(character_id)
    deleted: dict[str, int] = {}

    async with AsyncSessionLocal() as session:
        # Always wipe source_memory chunks (the regenerable layer).
        r = await session.execute(
            delete(MemoryChunk).where(
                MemoryChunk.character_id == char_uuid,
                MemoryChunk.chunk_type == "source_memory",
            )
        )
        deleted["chunks"] = r.rowcount or 0

        if wipe_ltm:
            for model, name in [
                (MemoryEvent, "events"),
                (UserPreference, "preferences"),
                (Relationship, "relationships"),
                (Entity, "entities"),
            ]:
                r = await session.execute(
                    delete(model).where(model.character_id == char_uuid)
                )
                deleted[name] = r.rowcount or 0
        await session.commit()

    # Arango mirror — uses a single AQL pass per collection so 9k-chunk
    # wipes are still fast. delete_character_data walks every vertex +
    # edge collection registered in ArangoGraphService.
    arango_summary: dict[str, Any] = {}
    try:
        arango_summary = ArangoGraphService().delete_character_data(str(character_id))
    except Exception as exc:
        arango_summary = {"error": str(exc)[:200]}

    return {"postgres_deleted": deleted, "arango": arango_summary, "wipe_ltm": wipe_ltm}


async def rechunk(character_id: str, wipe_ltm: bool = True) -> dict[str, Any]:
    """Wipe-and-rebuild for migrating a character onto a new chunking /
    extraction pipeline. Default wipe_ltm=True so downstream LTM rows
    don't dangle with broken evidence_chunk_ids pointing at deleted
    chunks. Use wipe_ltm=False only if you accept stale evidence links.
    """
    wiped = await wipe_character_memory(character_id, wipe_ltm=wipe_ltm)
    rebuilt = await run_full_pipeline(character_id)
    return {"wiped": wiped, "rebuilt": rebuilt}
