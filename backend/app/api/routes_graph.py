from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import Character, User
from app.services.arango_graph_service import ArangoGraphService

router = APIRouter(prefix="/characters", tags=["graph"])


async def _get_character(db: AsyncSession, user: User, character_id: str) -> Character:
    character = await db.get(Character, UUID(character_id))
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your character")
    return character


@router.get("/{character_id}/graph/overview")
async def graph_overview(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 80,
):
    character = await _get_character(db, user, character_id)
    try:
        return ArangoGraphService().graph_overview(str(character.id), limit=limit)
    except Exception as exc:
        return {"nodes": [], "edges": [], "error": str(exc)}


@router.get("/{character_id}/graph/search")
async def graph_search(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str = "",
    limit: int = 30,
):
    character = await _get_character(db, user, character_id)
    if not q.strip():
        return {"nodes": [], "edges": []}
    try:
        return ArangoGraphService().graph_search(str(character.id), q, limit=limit)
    except Exception as exc:
        return {"nodes": [], "edges": [], "error": str(exc)}


@router.get("/{character_id}/graph/events/{event_id}")
async def graph_event(
    character_id: str,
    event_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_character(db, user, character_id)
    try:
        related = ArangoGraphService().expand_related(event_id, str(character.id))
        return {"related": related}
    except Exception as exc:
        return {"related": [], "error": str(exc)}
