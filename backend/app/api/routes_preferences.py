"""Read API for UserPreference / CharacterTrait (one table, distinguished by
`subject`)."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import Character, User, UserPreference

router = APIRouter(prefix="/characters", tags=["memory-preferences"])


async def _get_character(db: AsyncSession, user: User, character_id: str) -> Character:
    character = await db.get(Character, UUID(character_id))
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your character")
    return character


@router.get("/{character_id}/preferences")
async def list_preferences(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    subject: Annotated[str | None, Query(pattern="^(user|character)$")] = None,
    polarity: Annotated[str | None, Query(pattern="^(like|dislike|prefer|avoid)$")] = None,
    limit: int = 50,
):
    character = await _get_character(db, user, character_id)
    stmt = select(UserPreference).where(
        UserPreference.character_id == character.id,
        UserPreference.status == "active",
    )
    if subject:
        stmt = stmt.where(UserPreference.subject == subject)
    if polarity:
        stmt = stmt.where(UserPreference.polarity == polarity)
    stmt = stmt.order_by(UserPreference.strength.desc(), UserPreference.created_at.desc()).limit(
        min(max(1, limit), 200)
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return {
        "items": [
            {
                "id": str(row.id),
                "subject": row.subject,
                "polarity": row.polarity,
                "target": row.target,
                "target_entity_id": str(row.target_entity_id) if row.target_entity_id else None,
                "strength": row.strength,
                "evidence_chunk_ids": row.evidence_chunk_ids,
                "embedding_status": row.embedding_status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "count": len(rows),
    }
