from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import Character, CharacterMemory, CharacterPersona, User
from app.services.version_service import VersionService

router = APIRouter(prefix="/characters", tags=["memory"])


async def _get_character(db: AsyncSession, user: User, character_id: str) -> Character:
    character = await db.get(Character, UUID(character_id))
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your character")
    return character


@router.get("/{character_id}/memory")
async def get_memory(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_character(db, user, character_id)
    result = await db.execute(
        select(CharacterMemory)
        .where(CharacterMemory.character_id == character.id)
        .order_by(CharacterMemory.version.desc())
        .limit(1)
    )
    memory = result.scalar_one_or_none()
    if not memory:
        return {"version": None, "markdown": "", "timeline": [], "key_events": []}
    return {
        "version": memory.version,
        "markdown": memory.markdown_content,
        "timeline": memory.timeline,
        "key_events": memory.key_events,
        "places": memory.places,
        "inside_jokes": memory.inside_jokes,
        "conflict_patterns": memory.conflict_patterns,
        "sweet_moments": memory.sweet_moments,
        "evidence_refs": memory.evidence_refs,
    }


@router.get("/{character_id}/persona")
async def get_persona(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_character(db, user, character_id)
    result = await db.execute(
        select(CharacterPersona)
        .where(CharacterPersona.character_id == character.id)
        .order_by(CharacterPersona.version.desc())
        .limit(1)
    )
    persona = result.scalar_one_or_none()
    if not persona:
        return {"version": None, "markdown": "", "layer0_hard_rules": []}
    return {
        "version": persona.version,
        "markdown": persona.markdown_content,
        "layer0_hard_rules": persona.layer0_hard_rules,
        "identity": persona.identity,
        "speaking_style": persona.speaking_style,
        "emotional_patterns": persona.emotional_patterns,
        "relationship_behavior": persona.relationship_behavior,
        "evidence_refs": persona.evidence_refs,
    }


@router.get("/{character_id}/versions")
async def list_versions(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_character(db, user, character_id)
    return await VersionService(db).list_versions(str(character.id))


@router.post("/{character_id}/rollback")
async def rollback(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    target_version_id: str = Body(..., embed=True),
):
    character = await _get_character(db, user, character_id)
    return await VersionService(db).rollback(
        str(character.id), target_version_id, user_label=str(user.id)
    )
