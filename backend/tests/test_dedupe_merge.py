"""Verify the cosine>=0.9 merge path inside event_build_service and
preference_extraction_service. Uses MagicMock for db / graph / LLM so no
real Postgres/Arango/SiliconFlow connection is needed."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.models import MemoryEvent, UserPreference


def _make_event(character_id, title, summary, source_chunk_ids, salience):
    event = MemoryEvent(
        character_id=character_id,
        title=title,
        summary=summary,
        source_chunk_ids=list(source_chunk_ids),
        salience_score=salience,
        confidence=70,
        embedding_status="pending",
        status="active",
    )
    event.id = uuid4()
    event.meta = {}
    event.participants = []
    event.significance = None
    return event


def _make_preference(character_id, subject, polarity, target):
    pref = UserPreference(
        character_id=character_id,
        subject=subject,
        polarity=polarity,
        target=target,
        strength=60,
        evidence_chunk_ids=[],
        embedding_status="pending",
        status="active",
    )
    pref.id = uuid4()
    pref.meta = {}
    return pref


def _make_settings():
    return MagicMock(
        siliconflow_embedding_model="mock-embed",
        siliconflow_embedding_dimensions=1024,
    )


@pytest.mark.asyncio
async def test_event_embed_merges_when_similarity_clears_threshold():
    from app.services.event_build_service import EventBuildService

    service = EventBuildService.__new__(EventBuildService)
    service.settings = _make_settings()

    char_id = uuid4()
    existing = _make_event(char_id, "一起爬山", "周末爬了泰山", ["c1", "c2"], 70)
    new_event = _make_event(char_id, "爬山", "去泰山爬山", ["c3"], 60)

    service.siliconflow = MagicMock()
    service.siliconflow.create_embeddings = AsyncMock(
        return_value={"data": [{"embedding": [0.1] * 1024}]}
    )
    service.graph = MagicMock()
    service.graph.find_similar = MagicMock(
        return_value={"_key": str(existing.id), "memory_event_id": str(existing.id), "similarity": 0.94}
    )
    service.graph.upsert_event_vector = MagicMock()

    service.db = MagicMock()
    service.db.get = AsyncMock(return_value=existing)
    service.db.commit = AsyncMock()

    stats = await service._embed_events(str(char_id), [new_event])

    assert stats == {"embedded": 0, "merged": 1}
    assert new_event.status == "merged"
    assert new_event.meta["merged_into"] == str(existing.id)
    assert new_event.meta["merge_similarity"] == pytest.approx(0.94)
    # Existing row absorbed the new chunk ids and bumped salience.
    assert "c3" in existing.source_chunk_ids
    assert existing.salience_score == 70  # max(70, 60)
    assert existing.meta["merged_count"] == 1
    # No vector write for the merged duplicate.
    service.graph.upsert_event_vector.assert_not_called()


@pytest.mark.asyncio
async def test_event_embed_keeps_distinct_when_below_threshold():
    from app.services.event_build_service import EventBuildService

    service = EventBuildService.__new__(EventBuildService)
    service.settings = _make_settings()

    char_id = uuid4()
    new_event = _make_event(char_id, "考试", "高数期末", ["c5"], 65)

    service.siliconflow = MagicMock()
    service.siliconflow.create_embeddings = AsyncMock(
        return_value={"data": [{"embedding": [0.2] * 1024}]}
    )
    service.graph = MagicMock()
    service.graph.find_similar = MagicMock(return_value=None)  # no near-duplicate
    service.graph.upsert_event_vector = MagicMock()
    service.db = MagicMock()
    service.db.get = AsyncMock(return_value=None)
    service.db.commit = AsyncMock()

    stats = await service._embed_events(str(char_id), [new_event])

    assert stats == {"embedded": 1, "merged": 0}
    assert new_event.status == "active"
    assert new_event.embedding_status == "embedded"
    service.graph.upsert_event_vector.assert_called_once()


@pytest.mark.asyncio
async def test_preference_embed_merges_paraphrase():
    from app.services.preference_extraction_service import PreferenceExtractionService

    service = PreferenceExtractionService.__new__(PreferenceExtractionService)
    service.settings = _make_settings()

    char_id = uuid4()
    existing = _make_preference(char_id, "user", "like", "辣的")
    existing.evidence_chunk_ids = ["e1"]
    existing.strength = 70

    new_pref = _make_preference(char_id, "user", "like", "辣食物")
    new_pref.evidence_chunk_ids = ["e2"]
    new_pref.strength = 60

    service.siliconflow = MagicMock()
    service.siliconflow.create_embeddings = AsyncMock(
        return_value={"data": [{"embedding": [0.3] * 1024}]}
    )
    service.graph = MagicMock()
    service.graph.find_similar = MagicMock(
        return_value={"_key": str(existing.id), "preference_id": str(existing.id), "similarity": 0.91}
    )
    service.graph.upsert_preference_vector = MagicMock()

    service.db = MagicMock()
    service.db.get = AsyncMock(return_value=existing)
    service.db.commit = AsyncMock()

    stats = await service._embed_preferences(str(char_id), [new_pref])

    assert stats == {"embedded": 0, "merged": 1}
    assert new_pref.status == "merged"
    assert new_pref.meta["merged_into"] == str(existing.id)
    assert "e2" in existing.evidence_chunk_ids
    assert existing.strength == 70
    service.graph.upsert_preference_vector.assert_not_called()


@pytest.mark.asyncio
async def test_preference_embed_does_not_merge_across_subjects():
    """A user-side preference for X should NOT merge into a character-side
    preference for X — they're different entities semantically."""
    from app.services.preference_extraction_service import PreferenceExtractionService

    service = PreferenceExtractionService.__new__(PreferenceExtractionService)
    service.settings = _make_settings()

    char_id = uuid4()
    existing = _make_preference(char_id, "character", "like", "辣的")
    new_pref = _make_preference(char_id, "user", "like", "辣的")

    service.siliconflow = MagicMock()
    service.siliconflow.create_embeddings = AsyncMock(
        return_value={"data": [{"embedding": [0.3] * 1024}]}
    )
    service.graph = MagicMock()
    service.graph.find_similar = MagicMock(
        return_value={"_key": str(existing.id), "preference_id": str(existing.id), "similarity": 0.93}
    )
    service.graph.upsert_preference_vector = MagicMock()
    service.db = MagicMock()
    service.db.get = AsyncMock(return_value=existing)
    service.db.commit = AsyncMock()

    stats = await service._embed_preferences(str(char_id), [new_pref])

    # find_similar matched but the subject differs → no merge, fall through to upsert.
    assert stats == {"embedded": 1, "merged": 0}
    assert new_pref.status == "active"
    service.graph.upsert_preference_vector.assert_called_once()
