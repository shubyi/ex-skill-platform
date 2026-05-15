import json
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import (
    Character,
    CharacterSource,
    Conversation,
    MemoryChunk,
    Message,
    SourceFragment,
    User,
)
from app.services.audit_service import AuditService

router = APIRouter(prefix="/me", tags=["privacy"])


async def _get_owned_character(db: AsyncSession, user: User, character_id: str) -> Character:
    character = await db.get(Character, UUID(character_id))
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id:
        raise HTTPException(403, "not your character")
    return character


@router.delete("/characters/{character_id}/sources")
async def delete_sources(
    character_id: str,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    sources_q = await db.execute(
        select(CharacterSource).where(CharacterSource.character_id == character.id)
    )
    sources = list(sources_q.scalars().all())
    for s in sources:
        if s.object_key:
            try:
                Path(s.object_key).unlink(missing_ok=True)
            except Exception:
                pass
    await db.execute(delete(SourceFragment).where(SourceFragment.character_id == character.id))
    await db.execute(delete(CharacterSource).where(CharacterSource.character_id == character.id))
    await AuditService(db).log("privacy.sources_deleted", user.id, character.id, request)
    await db.commit()
    return {"ok": True, "deleted_sources": len(sources)}


@router.get("/export")
async def export_my_data(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    chars_q = await db.execute(select(Character).where(Character.user_id == user.id))
    characters = list(chars_q.scalars().all())
    payload = []
    for ch in characters:
        sources_q = await db.execute(
            select(CharacterSource).where(CharacterSource.character_id == ch.id)
        )
        chunks_q = await db.execute(
            select(MemoryChunk).where(MemoryChunk.character_id == ch.id)
        )
        convs_q = await db.execute(
            select(Conversation).where(Conversation.character_id == ch.id, Conversation.user_id == user.id)
        )
        conv_ids = [c.id for c in convs_q.scalars().all()]
        msgs = []
        if conv_ids:
            msgs_q = await db.execute(
                select(Message).where(Message.conversation_id.in_(conv_ids))
            )
            msgs = [
                {"role": m.role, "content": m.content, "conversation_id": str(m.conversation_id)}
                for m in msgs_q.scalars().all()
            ]
        payload.append(
            {
                "character": {
                    "id": str(ch.id),
                    "slug": ch.slug,
                    "display_name": ch.display_name,
                    "description": ch.description,
                },
                "sources": [
                    {"id": str(s.id), "filename": s.original_filename, "status": s.status}
                    for s in sources_q.scalars().all()
                ],
                "memory_chunks": [
                    {"id": str(c.id), "content": c.content, "title": c.title}
                    for c in chunks_q.scalars().all()
                ],
                "messages": msgs,
            }
        )
    return {"user": {"id": str(user.id), "email": user.email}, "characters": payload}
