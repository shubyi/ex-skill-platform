from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Character, Entity, MemoryChunk
from app.services.arango_graph_service import ArangoGraphService


def _entity_collection(entity_type: str) -> str:
    mapping = {
        "person": "persons",
        "place": "places",
        "event": "memory_events",
        "phrase": "speech_habits",
        "emotion": "emotions",
    }
    return mapping.get(entity_type, "objects")


class GraphBuildService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.graph = ArangoGraphService()

    async def build_from_postgres(self, character_id: str) -> dict:
        character = await self.db.get(Character, UUID(character_id))
        if not character:
            return {"ok": False, "reason": "character_not_found"}

        self.graph.upsert_vertex(
            "characters",
            {
                "_key": str(character.id),
                "character_id": str(character.id),
                "display_name": character.display_name,
                "relationship_type": character.relationship_type,
            },
        )

        entities_q = await self.db.execute(
            select(Entity).where(Entity.character_id == UUID(character_id))
        )
        entity_rows = list(entities_q.scalars().all())
        entity_collection_by_id: dict[str, str] = {}
        for entity in entity_rows:
            collection = _entity_collection(entity.entity_type)
            entity_collection_by_id[str(entity.id)] = collection
            self.graph.upsert_vertex(
                collection,
                {
                    "_key": str(entity.id),
                    "character_id": str(entity.character_id),
                    "entity_type": entity.entity_type,
                    "canonical_name": entity.canonical_name,
                    "aliases": entity.aliases or [],
                    "confidence": entity.confidence,
                },
            )
            # No `characters/* → entity` bookkeeping edge — the relationship
            # is already on the vertex (`character_id` field). Emitting one
            # untyped association per entity floods graph_overview with
            # hundreds of meaningless edges that crowd out the real
            # entity↔entity edges (relation_type/strength) the user cares
            # about. Filtering at read-time still works but wastes Arango
            # storage/index space — better to not write them.

        chunks_q = await self.db.execute(
            select(MemoryChunk).where(MemoryChunk.character_id == UUID(character_id))
        )
        chunks = list(chunks_q.scalars().all())
        for chunk in chunks:
            self.graph.upsert_vertex(
                "memory_chunks",
                {
                    "_key": str(chunk.id),
                    "character_id": str(chunk.character_id),
                    "title": chunk.title,
                    "summary": chunk.summary,
                    "content": chunk.content,
                    "chunk_type": chunk.chunk_type,
                    "salience_score": chunk.salience_score,
                },
            )
            self.graph.upsert_edge(
                "recalls",
                f"characters/{character.id}",
                f"memory_chunks/{chunk.id}",
                {"character_id": str(character.id)},
            )
            for entity_id in chunk.entity_ids or []:
                collection = entity_collection_by_id.get(str(entity_id))
                if not collection:
                    continue
                self.graph.upsert_edge(
                    "mentioned_in",
                    f"{collection}/{entity_id}",
                    f"memory_chunks/{chunk.id}",
                    {"character_id": str(character.id)},
                )

        return {"ok": True, "entities": len(entity_rows), "chunks": len(chunks)}
