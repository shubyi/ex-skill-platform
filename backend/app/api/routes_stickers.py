"""Per-character sticker (表情包) CRUD + signed file serving."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token, get_current_user
from app.db.postgres import get_db
from app.models import CharacterSticker, User
from app.services import sticker_service
from app.services.chat_uploads import sign_path, verify_signature
from app.api.routes_characters import _get_owned_character

router = APIRouter(tags=["stickers"])


class StickerPatch(BaseModel):
    short_name: str | None = None
    caption: str | None = None
    emotion_tags: list[str] | None = None


def _serialize(s: CharacterSticker) -> dict:
    rel = sticker_service.relative_url_for(s)
    return {
        "id": str(s.id),
        "character_id": str(s.character_id),
        "short_name": s.short_name,
        "caption": s.caption or "",
        "emotion_tags": s.emotion_tags or [],
        "source": s.source,
        "use_count": s.use_count or 0,
        "size": s.size,
        "mime": s.mime,
        "url": sign_path(rel),
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


@router.get("/characters/{character_id}/stickers")
async def list_stickers(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    items = await sticker_service.list_stickers(db, character.id)
    return [_serialize(s) for s in items]


@router.post("/characters/{character_id}/stickers")
async def upload_sticker(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
    short_name: str | None = Form(default=None),
    caption: str | None = Form(default=None),
):
    """Upload a single sticker. If short_name/caption are omitted the
    server vision-captions the image automatically."""
    character = await _get_owned_character(db, user, character_id)
    mime = (file.content_type or "").lower()
    if mime not in sticker_service.ALLOWED_MIMES:
        raise HTTPException(415, f"unsupported sticker mime {mime}")
    data = await file.read(sticker_service.MAX_STICKER_BYTES + 1)
    if len(data) > sticker_service.MAX_STICKER_BYTES:
        raise HTTPException(
            413,
            f"sticker too large (max {sticker_service.MAX_STICKER_BYTES // 1024 // 1024}MB)",
        )
    try:
        sticker, created = await sticker_service.add_sticker(
            db,
            character_id=character.id,
            image_bytes=data,
            mime=mime,
            source="manual",
            short_name=(short_name or None),
            caption=(caption or None),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    await db.commit()
    await db.refresh(sticker)
    return {**_serialize(sticker), "deduped": not created}


@router.patch("/characters/{character_id}/stickers/{sticker_id}")
async def patch_sticker(
    character_id: str,
    sticker_id: str,
    payload: StickerPatch,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    sticker = await db.get(CharacterSticker, UUID(sticker_id))
    if not sticker or sticker.character_id != character.id:
        raise HTTPException(404, "sticker not found")
    if payload.short_name is not None:
        new = payload.short_name.strip()[:16]
        if not new:
            raise HTTPException(400, "short_name cannot be empty")
        if new != sticker.short_name:
            sticker.short_name = await sticker_service._ensure_unique_short_name(
                db, character.id, new
            )
    if payload.caption is not None:
        sticker.caption = payload.caption.strip()[:255]
    if payload.emotion_tags is not None:
        sticker.emotion_tags = [str(t).strip()[:16] for t in payload.emotion_tags if str(t).strip()][:5]
    await db.commit()
    await db.refresh(sticker)
    return _serialize(sticker)


@router.delete("/characters/{character_id}/stickers/{sticker_id}", status_code=204)
async def delete_sticker(
    character_id: str,
    sticker_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    sticker = await db.get(CharacterSticker, UUID(sticker_id))
    if not sticker or sticker.character_id != character.id:
        raise HTTPException(404, "sticker not found")
    try:
        p = Path(sticker.file_path)
        if p.is_file():
            p.unlink()
    except OSError:
        pass
    await db.delete(sticker)
    await db.commit()


_optional_oauth = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def _user_id_from_bearer(token: str | None) -> str | None:
    if not token:
        return None
    try:
        payload = decode_token(token)
    except HTTPException:
        return None
    return payload.get("sub")


@router.get("/chat/stickers/{character_id}/{filename}")
async def download_sticker(
    character_id: str,
    filename: str,
    exp: int | None = Query(default=None),
    sig: str | None = Query(default=None),
    bearer: Annotated[str | None, Depends(_optional_oauth)] = None,
):
    if "/" in filename or ".." in filename or filename.startswith("."):
        raise HTTPException(400, "invalid filename")
    rel = f"/api/chat/stickers/{character_id}/{filename}"
    authorized = False
    if sig and exp is not None and verify_signature(rel, int(exp), sig):
        authorized = True
    if not authorized and _user_id_from_bearer(bearer):
        authorized = True
    if not authorized:
        raise HTTPException(401, "unauthorized")
    path = sticker_service.sticker_dir_for(character_id) / filename
    if not path.is_file():
        raise HTTPException(404, "sticker not found")
    return FileResponse(path)
