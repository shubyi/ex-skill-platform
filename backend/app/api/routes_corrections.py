from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import Character, CharacterCorrection, User
from app.schemas.api import CorrectionCreate
from app.services.correction_service import CorrectionService

router = APIRouter(prefix="/characters", tags=["corrections"])


def _serialize(c: CharacterCorrection) -> dict:
    return {
        "id": str(c.id),
        "rule_type": c.rule_type,
        "correction_rule": c.correction_rule,
        "user_feedback": c.user_feedback,
        "strength": c.strength,
        "status": c.status,
        "original_assistant_message": c.original_assistant_message,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


async def _get_character(db: AsyncSession, user: User, character_id: str) -> Character:
    character = await db.get(Character, UUID(character_id))
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your character")
    return character


@router.post("/{character_id}/corrections")
async def create_correction(
    character_id: str,
    payload: CorrectionCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_character(db, user, character_id)
    correction = await CorrectionService(db).create_correction(
        character_id=str(character.id),
        user_id=user.id,
        user_feedback=payload.user_feedback,
        original_assistant_message=payload.original_assistant_message,
        conversation_id=payload.conversation_id,
        message_id=payload.message_id,
    )
    return _serialize(correction)


@router.get("/{character_id}/corrections")
async def list_corrections(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_character(db, user, character_id)
    rows = await CorrectionService(db).list_all(str(character.id))
    return [_serialize(c) for c in rows]


@router.delete("/{character_id}/corrections/{correction_id}")
async def delete_correction(
    character_id: str,
    correction_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await _get_character(db, user, character_id)
    await CorrectionService(db).deactivate(correction_id)
    return {"ok": True}
