"""Read API for the Relationship table — typed edges between Entity rows.
Returns the entity names alongside the IDs so the frontend doesn't need a
second round-trip just to render."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import Character, Entity, Relationship, User

router = APIRouter(prefix="/characters", tags=["memory-relationships"])


async def _get_character(db: AsyncSession, user: User, character_id: str) -> Character:
    character = await db.get(Character, UUID(character_id))
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your character")
    return character


@router.get("/{character_id}/relationships")
async def list_relationships(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
):
    character = await _get_character(db, user, character_id)
    rels_q = await db.execute(
        select(Relationship)
        .where(
            Relationship.character_id == character.id,
            Relationship.status == "active",
        )
        .order_by(Relationship.strength.desc(), Relationship.last_seen_at.desc().nullslast())
        .limit(min(max(1, limit), 500))
    )
    relationships = list(rels_q.scalars().all())
    if not relationships:
        return {"items": [], "count": 0}

    needed_ids: set[UUID] = set()
    for rel in relationships:
        needed_ids.add(rel.from_entity_id)
        needed_ids.add(rel.to_entity_id)
    entities_q = await db.execute(
        select(Entity).where(Entity.id.in_(list(needed_ids)))
    )
    by_id = {e.id: e for e in entities_q.scalars().all()}

    return {
        "items": [
            {
                "id": str(rel.id),
                "relation_type": rel.relation_type,
                "strength": rel.strength,
                "from_entity": _serialize_entity(by_id.get(rel.from_entity_id)),
                "to_entity": _serialize_entity(by_id.get(rel.to_entity_id)),
                "evidence_chunk_ids": rel.evidence_chunk_ids,
                "last_seen_at": rel.last_seen_at.isoformat() if rel.last_seen_at else None,
            }
            for rel in relationships
        ],
        "count": len(relationships),
    }


def _serialize_entity(entity: Entity | None) -> dict | None:
    if entity is None:
        return None
    return {
        "id": str(entity.id),
        "entity_type": entity.entity_type,
        "canonical_name": entity.canonical_name,
        "summary": entity.summary,
    }
