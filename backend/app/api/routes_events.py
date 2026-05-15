"""Read API for the MemoryEvent table — used by the frontend memory inspector
to render the structured event list. Mirrors routes_memory.py shape."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import Character, MemoryEvent, User

router = APIRouter(prefix="/characters", tags=["memory-events"])


async def _get_character(db: AsyncSession, user: User, character_id: str) -> Character:
    character = await db.get(Character, UUID(character_id))
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your character")
    return character


@router.get("/{character_id}/events")
async def list_events(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 50,
):
    character = await _get_character(db, user, character_id)
    result = await db.execute(
        select(MemoryEvent)
        .where(
            MemoryEvent.character_id == character.id,
            MemoryEvent.status == "active",
        )
        .order_by(MemoryEvent.salience_score.desc().nullslast(), MemoryEvent.time_start.desc().nullslast())
        .limit(min(max(1, limit), 200))
    )
    rows = result.scalars().all()
    return {
        "items": [
            {
                "id": str(row.id),
                "title": row.title,
                "summary": row.summary,
                "significance": row.significance,
                "participants": row.participants,
                "source_chunk_ids": row.source_chunk_ids,
                "time_start": row.time_start.isoformat() if row.time_start else None,
                "time_end": row.time_end.isoformat() if row.time_end else None,
                "salience_score": row.salience_score,
                "embedding_status": row.embedding_status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.get("/{character_id}/events/{event_id}")
async def get_event(
    character_id: str,
    event_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_character(db, user, character_id)
    event = await db.get(MemoryEvent, UUID(event_id))
    if not event or event.character_id != character.id:
        raise HTTPException(404, "event not found")
    return {
        "id": str(event.id),
        "character_id": str(event.character_id),
        "title": event.title,
        "summary": event.summary,
        "significance": event.significance,
        "participants": event.participants,
        "source_chunk_ids": event.source_chunk_ids,
        "time_start": event.time_start.isoformat() if event.time_start else None,
        "time_end": event.time_end.isoformat() if event.time_end else None,
        "salience_score": event.salience_score,
        "confidence": event.confidence,
        "embedding_status": event.embedding_status,
        "meta": event.meta,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }
