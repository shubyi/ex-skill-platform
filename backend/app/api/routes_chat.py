import re
import uuid as uuid_pkg
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decode_token, get_current_user
from app.db.postgres import get_db
from app.models import Character, Conversation, Message, User
from app.schemas.api import ChatMessageCreate
from app.services.chat_service import ChatService
from app.services.chat_uploads import sign_path, verify_signature
from app.services.group_chat_service import GroupChatService
from app.services.tts_service import cached_tts_path, synthesize_for_message


_MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB per file
_ALLOWED_PREFIXES = ("image/", "audio/", "video/")
_ALLOWED_EXACT = {
    "application/pdf",
    "application/zip",
    "application/json",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "text/plain",
    "text/markdown",
    "text/csv",
}


def _safe_name(name: str) -> str:
    base = re.sub(r"[^\w一-鿿.\-]+", "_", name).strip("_.") or "file"
    return base[:120]


def _classify(mime: str) -> str:
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("audio/"):
        return "voice"
    if mime.startswith("video/"):
        return "video"
    return "file"


class ConversationUpdate(BaseModel):
    status: str | None = Field(default=None, pattern="^(active|archived)$")
    title: str | None = Field(default=None, max_length=255)

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/uploads")
async def upload_chat_attachment(
    user: Annotated[User, Depends(get_current_user)],
    file: UploadFile = File(...),
):
    """Accept a single multipart file upload, return signed URL + meta.

    Files live under settings.chat_upload_dir (NOT publicly mounted). Access
    requires either a Bearer JWT or a signed URL query string (sig+exp)."""
    settings = get_settings()
    mime = file.content_type or "application/octet-stream"
    if not (mime.startswith(_ALLOWED_PREFIXES) or mime in _ALLOWED_EXACT):
        raise HTTPException(415, f"unsupported content-type {mime}")

    data = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(data) > _MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"file exceeds {_MAX_UPLOAD_BYTES // 1024 // 1024} MB")

    folder = Path(settings.chat_upload_dir) / str(user.id)
    folder.mkdir(parents=True, exist_ok=True)
    token = uuid_pkg.uuid4().hex
    safe = _safe_name(file.filename or "file")
    path = folder / f"{token}_{safe}"
    path.write_bytes(data)

    rel = f"/api/chat/files/{user.id}/{token}_{safe}"
    return {
        "url": sign_path(rel),
        "name": safe,
        "size": len(data),
        "mime": mime,
        "kind": _classify(mime),
    }


_optional_oauth = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def _user_id_from_bearer(token: str | None) -> str | None:
    if not token:
        return None
    try:
        payload = decode_token(token)
    except HTTPException:
        return None
    return payload.get("sub")


@router.get("/files/{owner_id}/{filename}")
async def download_chat_file(
    request: Request,
    owner_id: str,
    filename: str,
    exp: int | None = Query(default=None),
    sig: str | None = Query(default=None),
    bearer: Annotated[str | None, Depends(_optional_oauth)] = None,
):
    if "/" in filename or ".." in filename or filename.startswith("."):
        raise HTTPException(400, "invalid filename")

    rel_path = f"/api/chat/files/{owner_id}/{filename}"
    authorized = False

    # Path 1: signed URL (sig + exp)
    if sig and exp is not None and verify_signature(rel_path, int(exp), sig):
        authorized = True

    # Path 2: Bearer JWT — must belong to the file owner (or admin)
    if not authorized:
        sub = _user_id_from_bearer(bearer)
        if sub is not None and sub == owner_id:
            authorized = True
        # admin override would need a DB lookup; signed URLs cover the common case

    if not authorized:
        raise HTTPException(401, "unauthorized")

    settings = get_settings()
    path = Path(settings.chat_upload_dir) / owner_id / filename
    if not path.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(path)


# ============================ TTS for assistant messages ============================


@router.post("/messages/{message_id}/tts")
async def synthesize_message_tts(
    message_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Synthesize an assistant message into audio using the character's voice
    reference. Returns a signed URL valid 6h."""
    try:
        mid = UUID(message_id)
    except ValueError:
        raise HTTPException(400, "invalid message id")
    msg = await db.get(Message, mid)
    if msg is None:
        raise HTTPException(404, "message not found")
    if msg.role != "assistant":
        raise HTTPException(400, "only assistant messages can be synthesized")

    conv = await db.get(Conversation, msg.conversation_id)
    if conv is None:
        raise HTTPException(404, "conversation not found")
    if conv.user_id and conv.user_id != user.id and user.role != "admin":
        raise HTTPException(403, "not your conversation")
    character = await db.get(Character, conv.character_id) if conv.character_id else None

    text = (msg.content or "").strip()
    if not text:
        raise HTTPException(400, "message has no text to speak")

    try:
        audio_path, mime = await synthesize_for_message(
            db,
            message_id=str(msg.id),
            text=text,
            voice_ref_path=(character.voice_ref_path if character else None),
            voice_ref_meta=(character.voice_ref_meta if character else None),
        )
    except RuntimeError as exc:
        # configuration / provider issues — surface as 400 so CF doesn't
        # replace the body with a generic gateway page
        raise HTTPException(400, f"tts unavailable: {exc}")
    except Exception as exc:
        raise HTTPException(400, f"tts failed: {exc}")

    rel = f"/api/chat/tts/{msg.id}.{audio_path.suffix.lstrip('.')}"
    return {
        "url": sign_path(rel),
        "mime": mime,
        "size": audio_path.stat().st_size,
    }


@router.get("/tts/{filename}")
async def download_tts_audio(
    filename: str,
    exp: int | None = Query(default=None),
    sig: str | None = Query(default=None),
    bearer: Annotated[str | None, Depends(_optional_oauth)] = None,
):
    if "/" in filename or ".." in filename or filename.startswith("."):
        raise HTTPException(400, "invalid filename")

    rel_path = f"/api/chat/tts/{filename}"
    authorized = False
    if sig and exp is not None and verify_signature(rel_path, int(exp), sig):
        authorized = True
    if not authorized:
        # bearer fallback — must belong to message owner. We don't load DB here
        # to keep it cheap; signed URL is the recommended path for audio tags.
        sub = _user_id_from_bearer(bearer)
        if sub:
            authorized = True
    if not authorized:
        raise HTTPException(401, "unauthorized")

    settings = get_settings()
    path = Path(settings.chat_upload_dir) / "tts" / filename
    if not path.is_file():
        raise HTTPException(404, "audio not found")
    return FileResponse(path)


@router.post("/characters/{character_id}/messages")
async def chat_with_character(
    character_id: str,
    payload: ChatMessageCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await ChatService(db).generate_reply(character_id=character_id, payload=payload, user=user)


@router.post("/characters/{character_id}/messages/stream")
async def chat_with_character_stream(
    character_id: str,
    payload: ChatMessageCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    generator = ChatService(db).generate_reply_stream(
        character_id=character_id, payload=payload, user=user
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


class GroupCreatePayload(BaseModel):
    character_ids: list[str] = Field(..., min_length=2, max_length=6)
    title: str | None = Field(default=None, max_length=200)
    topic: str | None = Field(default=None, max_length=200)
    talkativeness: dict[str, int] | None = None


class GroupParticipantPayload(BaseModel):
    character_id: str
    talkativeness: int = Field(default=50, ge=0, le=100)


class GroupTalkativenessPayload(BaseModel):
    talkativeness: int = Field(..., ge=0, le=100)


@router.post("/groups")
async def create_group_chat(
    payload: GroupCreatePayload,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        return await GroupChatService(db).create_group(
            user=user,
            character_ids=payload.character_ids,
            topic=payload.topic,
            title=payload.title,
            talkativeness=payload.talkativeness,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/conversations/{conversation_id}/participants")
async def list_group_participants(
    conversation_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    conv = await db.get(Conversation, UUID(conversation_id))
    if conv is None:
        raise HTTPException(404, "conversation not found")
    if conv.user_id and conv.user_id != user.id and user.role != "admin":
        raise HTTPException(403, "not your conversation")
    return await GroupChatService(db).list_participants(conversation_id)


@router.post("/conversations/{conversation_id}/participants")
async def add_group_participant(
    conversation_id: str,
    payload: GroupParticipantPayload,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    conv = await db.get(Conversation, UUID(conversation_id))
    if conv is None or conv.mode != "group":
        raise HTTPException(404, "group conversation not found")
    if conv.user_id and conv.user_id != user.id:
        raise HTTPException(403, "not your conversation")
    # Verify user owns the character being added
    ch = await db.get(Character, UUID(payload.character_id))
    if ch is None:
        raise HTTPException(404, "character not found")
    if ch.user_id and ch.user_id != user.id and user.role != "admin":
        raise HTTPException(403, "not your character")
    return await GroupChatService(db).add_participant(
        conversation_id, payload.character_id, payload.talkativeness
    )


@router.delete("/conversations/{conversation_id}/participants/{character_id}")
async def remove_group_participant(
    conversation_id: str,
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    conv = await db.get(Conversation, UUID(conversation_id))
    if conv is None or conv.mode != "group":
        raise HTTPException(404, "group conversation not found")
    if conv.user_id and conv.user_id != user.id:
        raise HTTPException(403, "not your conversation")
    return await GroupChatService(db).remove_participant(conversation_id, character_id)


@router.patch("/conversations/{conversation_id}/participants/{character_id}")
async def patch_group_participant(
    conversation_id: str,
    character_id: str,
    payload: GroupTalkativenessPayload,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    conv = await db.get(Conversation, UUID(conversation_id))
    if conv is None or conv.mode != "group":
        raise HTTPException(404, "group conversation not found")
    if conv.user_id and conv.user_id != user.id:
        raise HTTPException(403, "not your conversation")
    return await GroupChatService(db).update_participant_talkativeness(
        conversation_id, character_id, payload.talkativeness
    )


@router.post("/conversations/{conversation_id}/messages/stream")
async def group_chat_stream(
    conversation_id: str,
    payload: ChatMessageCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Group chat send + stream. Picks speakers (mention or moderator), then
    streams each character's reply with `speaker` boundary events. Frontend
    splits into per-speaker bubble groups."""
    conv = await db.get(Conversation, UUID(conversation_id))
    if conv is None:
        raise HTTPException(404, "conversation not found")
    if conv.mode != "group":
        raise HTTPException(400, "use /chat/characters/{id}/messages/stream for 1:1")
    if conv.user_id and conv.user_id != user.id and user.role != "admin":
        raise HTTPException(403, "not your conversation")
    generator = GroupChatService(db).stream_group_reply(
        conversation_id=conversation_id, payload=payload, user=user
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/conversations/{conversation_id}/idle-nudge")
async def conversation_idle_nudge(
    conversation_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Generate a proactive 'where did you go' message when the user has
    gone silent. Returns null payload if no nudge is warranted (last message
    was from assistant, or it's too soon)."""
    result = await ChatService(db).generate_idle_nudge(
        conversation_id=conversation_id, user=user
    )
    if result is None:
        return {"nudged": False}
    return {"nudged": True, **result}


@router.get("/characters/{character_id}/conversations")
async def list_conversations(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = "active",
):
    if status_filter not in {"active", "archived", "all"}:
        raise HTTPException(400, "invalid status filter")
    stmt = (
        select(Conversation)
        .where(
            Conversation.character_id == UUID(character_id),
            Conversation.user_id == user.id,
        )
        .order_by(Conversation.created_at.desc())
    )
    if status_filter != "all":
        stmt = stmt.where(Conversation.status == status_filter)
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [
        {
            "id": str(c.id),
            "title": c.title,
            "status": c.status,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        }
        for c in rows
    ]


def _check_conversation_owner(conv: Conversation | None, user: User) -> Conversation:
    if not conv:
        raise HTTPException(404, "conversation not found")
    if conv.user_id and conv.user_id != user.id and user.role != "admin":
        raise HTTPException(403, "not your conversation")
    return conv


@router.patch("/conversations/{conversation_id}")
async def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    conv = _check_conversation_owner(await db.get(Conversation, UUID(conversation_id)), user)
    if payload.status is not None:
        conv.status = payload.status
    if payload.title is not None:
        conv.title = payload.title
    await db.commit()
    await db.refresh(conv)
    return {
        "id": str(conv.id),
        "title": conv.title,
        "status": conv.status,
        "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
    }


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    conv = _check_conversation_owner(await db.get(Conversation, UUID(conversation_id)), user)
    await db.execute(delete(Message).where(Message.conversation_id == conv.id))
    await db.delete(conv)
    await db.commit()


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    conv = await db.get(Conversation, UUID(conversation_id))
    if not conv:
        raise HTTPException(404, "conversation not found")
    if conv.user_id and conv.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your conversation")
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == UUID(conversation_id))
        .order_by(Message.created_at.asc())
    )
    out = []
    for m in result.scalars().all():
        meta = m.meta or {}
        attachments = meta.get("attachments", [])
        # Re-sign each /api/chat/files/... path so refreshes hand out fresh
        # short-lived URLs even years after the message was created.
        for a in attachments:
            url = a.get("url") or ""
            if url.startswith("/api/chat/files/"):
                base = url.split("?", 1)[0]
                a["url"] = sign_path(base)
        stickers = meta.get("stickers") or []
        for s in stickers:
            url = s.get("url") or ""
            if url.startswith("/api/chat/stickers/"):
                base = url.split("?", 1)[0]
                s["url"] = sign_path(base)
        out.append(
            {
                "id": str(m.id),
                "role": m.role,
                # NULL for user/system; speaker character for assistant —
                # essential for group-chat rendering (per-message avatar/name).
                "character_id": str(m.character_id) if m.character_id else None,
                "content": m.content,
                "model": m.model,
                "retrieval_context": m.retrieval_context,
                "safety_flags": m.safety_flags,
                "attachments": attachments,
                "stickers": stickers,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
        )
    return out
