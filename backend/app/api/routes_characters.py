from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services.runtime_settings import effective_settings
from app.core.security import get_current_user
from app.db.postgres import AsyncSessionLocal, get_db
from app.models import Character, CharacterSource, Job, SourceFragment, User
from app.schemas.api import CharacterCreate, CharacterRead, PasteSourceCreate
from app.services.audit_service import AuditService
from app.services.billing_service import BillingService
from app.services.build_pipeline import rechunk as rechunk_pipeline
from app.services.build_pipeline import run_full_pipeline
from app.services.character_build_service import CharacterBuildService
from app.services.character_profile_service import CharacterProfileService
from app.services.entity_extraction_service import EntityExtractionService
from app.services.event_build_service import EventBuildService
from app.services.memory_forget_service import MemoryForgetService
from app.services.preference_extraction_service import PreferenceExtractionService
from app.services.relationship_extraction_service import RelationshipExtractionService
from app.services.chat_import_service import (
    extract_sticker_candidates_from_zip,
    import_chat_export,
    to_dict as import_to_dict,
)
from app.services import sticker_service
from app.services.document_parse_service import DocumentParseService
from app.services.moderation_service import ModerationService

router = APIRouter(prefix="/characters", tags=["characters"])


def serialize_character(character: Character) -> CharacterRead:
    return CharacterRead(
        id=str(character.id),
        slug=character.slug,
        display_name=character.display_name,
        description=character.description,
        relationship_type=character.relationship_type,
        avatar_url=character.avatar_url,
        status=character.status,
        visibility=character.visibility,
        metadata=character.meta or {},
        response_style=getattr(character, "response_style", "auto") or "auto",
    )


async def _get_owned_character(db: AsyncSession, user: User, character_id: str) -> Character:
    try:
        cid = UUID(character_id)
    except ValueError as exc:
        raise HTTPException(400, "invalid character id") from exc
    character = await db.get(Character, cid)
    if not character:
        raise HTTPException(404, "character not found")
    if character.user_id and character.user_id != user.id and user.plan != "admin":
        raise HTTPException(403, "not your character")
    return character


@router.post("", response_model=CharacterRead)
async def create_character(
    payload: CharacterCreate,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = Character(
        user_id=user.id,
        slug=payload.slug,
        display_name=payload.display_name,
        description=payload.description,
        relationship_type=payload.relationship_type,
        avatar_url=payload.avatar_url,
        meta=payload.metadata,
    )
    db.add(character)
    await db.flush()
    await AuditService(db).log("character.create", user.id, character.id, request)
    await db.commit()
    await db.refresh(character)
    return serialize_character(character)


@router.get("", response_model=list[CharacterRead])
async def list_characters(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    stmt = select(Character).order_by(Character.created_at.desc())
    if user.plan != "admin":
        stmt = stmt.where(Character.user_id == user.id)
    result = await db.execute(stmt)
    return [serialize_character(item) for item in result.scalars().all()]


@router.get("/{character_id}", response_model=CharacterRead)
async def get_character(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return serialize_character(character)


_AVATAR_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_AVATAR_MAX_BYTES = 5 * 1024 * 1024
_VOICE_EXTS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus"}
_VOICE_MAX_BYTES = 10 * 1024 * 1024  # ~30s of decent-quality wav


@router.post("/avatars/upload")
async def upload_avatar(
    user: Annotated[User, Depends(get_current_user)],
    file: UploadFile = File(...),
):
    """Upload an avatar image. Returns a public URL usable on /characters POST or PATCH."""
    suffix = Path(file.filename or "avatar.png").suffix.lower()
    if suffix not in _AVATAR_EXTS:
        raise HTTPException(400, f"unsupported image type: {suffix}")
    data = await file.read()
    if len(data) > _AVATAR_MAX_BYTES:
        raise HTTPException(413, "avatar too large (max 5MB)")
    settings = get_settings()
    avatar_dir = Path(settings.upload_dir) / "avatars" / str(user.id)
    avatar_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4()}{suffix}"
    (avatar_dir / stored_name).write_bytes(data)
    public_url = f"/uploads/avatars/{user.id}/{stored_name}"
    return {"avatar_url": public_url, "size": len(data)}


@router.post("/{character_id}/voice")
async def upload_character_voice(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
):
    """Upload a reference audio (5-30s recommended) used as voice clone source
    for TTS replies. Stored under chat_upload_dir/voice/{character_id}/...
    """
    character = await _get_owned_character(db, user, character_id)
    suffix = Path(file.filename or "voice.wav").suffix.lower()
    if suffix not in _VOICE_EXTS:
        raise HTTPException(400, f"unsupported audio type: {suffix}")
    data = await file.read(_VOICE_MAX_BYTES + 1)
    if len(data) > _VOICE_MAX_BYTES:
        raise HTTPException(413, f"voice ref too large (max {_VOICE_MAX_BYTES // 1024 // 1024}MB)")

    settings = get_settings()
    folder = Path(settings.chat_upload_dir) / "voice" / str(character.id)
    folder.mkdir(parents=True, exist_ok=True)
    # one ref per character — overwrite previous
    if character.voice_ref_path:
        prev = Path(character.voice_ref_path)
        try:
            if prev.is_file() and prev.is_relative_to(folder):
                prev.unlink()
        except (ValueError, OSError):
            pass
    stored = folder / f"{uuid4().hex}{suffix}"
    stored.write_bytes(data)
    character.voice_ref_path = str(stored)
    character.voice_ref_meta = {
        "size": len(data),
        "mime": file.content_type or f"audio/{suffix.lstrip('.')}",
        "filename": file.filename,
        "ext": suffix,
    }
    await db.commit()
    return {
        "ok": True,
        "size": len(data),
        "mime": character.voice_ref_meta.get("mime"),
        "has_voice": True,
    }


@router.delete("/{character_id}/voice", status_code=204)
async def delete_character_voice(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    if character.voice_ref_path:
        try:
            p = Path(character.voice_ref_path)
            if p.is_file():
                p.unlink()
        except OSError:
            pass
    character.voice_ref_path = None
    character.voice_ref_meta = {}
    await db.commit()


@router.get("/{character_id}/voice")
async def get_character_voice_info(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return {
        "has_voice": bool(character.voice_ref_path),
        "meta": character.voice_ref_meta or {},
    }


@router.patch("/{character_id}", response_model=CharacterRead)
async def update_character(
    character_id: str,
    payload: dict,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    for field in ("display_name", "description", "relationship_type", "avatar_url"):
        if field in payload:
            setattr(character, field, payload[field])
    if "response_style" in payload:
        if payload["response_style"] not in {"chat", "novel", "auto"}:
            raise HTTPException(400, "response_style must be chat | novel | auto")
        character.response_style = payload["response_style"]
    await AuditService(db).log("character.update", user.id, character.id, request)
    await db.commit()
    await db.refresh(character)
    return serialize_character(character)


@router.delete("/{character_id}")
async def delete_character(
    character_id: str,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    cid = character.id

    # Remove uploaded files for this character
    settings = get_settings()
    char_dir = Path(settings.upload_dir) / str(cid)
    if char_dir.exists():
        for entry in char_dir.iterdir():
            try:
                entry.unlink()
            except Exception:
                pass
        try:
            char_dir.rmdir()
        except Exception:
            pass

    # PostgreSQL cascade — order matters: dependents first
    await db.execute(text("DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE character_id = :cid)"), {"cid": cid})
    await db.execute(text("DELETE FROM character_corrections WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM conversations WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM character_versions WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM character_personas WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM character_memories WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM memory_chunks WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM source_fragments WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM character_sources WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM entities WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM moderation_events WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM jobs WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("DELETE FROM billing_ledger WHERE character_id = :cid"), {"cid": cid})
    await db.execute(text("UPDATE audit_logs SET character_id = NULL WHERE character_id = :cid"), {"cid": cid})
    await db.delete(character)

    await AuditService(db).log("character.delete", user.id, None, request)
    await db.commit()

    # Best-effort: drop ArangoDB graph data
    try:
        from app.services.arango_graph_service import ArangoGraphService

        ArangoGraphService().delete_character_data(str(cid))
    except Exception:
        pass

    return {"ok": True, "deleted": str(cid)}


@router.post("/{character_id}/sources/paste")
async def paste_source(
    character_id: str,
    payload: PasteSourceCreate,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    source = CharacterSource(
        character_id=character.id,
        source_type=payload.source_type,
        original_filename=payload.filename,
        status="parsed",
        meta={"ingest_mode": "paste"},
    )
    db.add(source)
    await db.flush()

    moderation_result = await ModerationService(db).scan_source(
        payload.content,
        source_id=source.id,
        user_id=user.id,
        character_id=character.id,
    )
    if moderation_result.get("decision") == "quarantine":
        source.status = "quarantined"

    fragment = SourceFragment(
        character_id=character.id,
        source_id=source.id,
        fragment_index=0,
        raw_text=payload.content,
        clean_text=payload.content.strip(),
        meta={"parser": "paste"},
    )
    db.add(fragment)
    await AuditService(db).log("source.paste", user.id, character.id, request)
    await db.commit()
    return {
        "source_id": str(source.id),
        "fragment_id": str(fragment.id),
        "status": source.status,
        "moderation": moderation_result,
    }


@router.get("/{character_id}/sources")
async def list_sources(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    result = await db.execute(
        select(CharacterSource)
        .where(CharacterSource.character_id == character.id)
        .order_by(CharacterSource.created_at.desc())
    )
    sources = result.scalars().all()
    return [
        {
            "id": str(item.id),
            "source_type": item.source_type,
            "original_filename": item.original_filename,
            "mime_type": item.mime_type,
            "file_size": item.file_size,
            "status": item.status,
            "metadata": item.meta or {},
            "created_at": item.created_at.isoformat() if item.created_at else None,
        }
        for item in sources
    ]


@router.post("/{character_id}/sources/upload")
async def upload_source(
    character_id: str,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
    use_mineru: bool = Form(False),
):
    character = await _get_owned_character(db, user, character_id)
    settings = get_settings()
    upload_dir = Path(settings.upload_dir) / str(character.id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "upload.bin").suffix
    stored_name = f"{uuid4()}{suffix}"
    path = upload_dir / stored_name
    data = await file.read()
    path.write_bytes(data)

    source = CharacterSource(
        character_id=character.id,
        source_type="uploaded_file",
        original_filename=file.filename,
        object_key=str(path),
        mime_type=file.content_type,
        file_size=len(data),
        status="uploaded",
        meta={"use_mineru": use_mineru},
    )
    db.add(source)
    await db.flush()

    parsed_text = ""
    if file.content_type and file.content_type.startswith("text/"):
        parsed_text = data.decode("utf-8", errors="ignore")
    elif suffix.lower() in {".txt", ".md", ".csv", ".mht"}:
        parsed_text = data.decode("utf-8", errors="ignore")

    if parsed_text.strip():
        moderation_result = await ModerationService(db).scan_source(
            parsed_text, source_id=source.id, user_id=user.id, character_id=character.id
        )
        if moderation_result.get("decision") == "quarantine":
            source.status = "quarantined"
        else:
            source.status = "parsed"
        fragment = SourceFragment(
            character_id=character.id,
            source_id=source.id,
            fragment_index=0,
            raw_text=parsed_text,
            clean_text=parsed_text.strip(),
            meta={"parser": "upload_text"},
        )
        db.add(fragment)
        await AuditService(db).log("source.upload", user.id, character.id, request)
        await db.commit()
        return {"source_id": str(source.id), "status": source.status, "parsed": True}
    elif use_mineru:
        await db.flush()
        parser = DocumentParseService(db)
        result = await parser.parse_local_file_with_agent(source, path, data)
        await AuditService(db).log("source.upload.mineru", user.id, character.id, request)
        await db.commit()
        return {"source_id": str(source.id), **result}

    await AuditService(db).log("source.upload", user.id, character.id, request)
    await db.commit()
    return {"source_id": str(source.id), "status": source.status, "parsed": False}


_CHAT_IMPORT_MAX_BYTES = 50 * 1024 * 1024


async def _ingest_stickers_from_zip(character_id: UUID, payload: bytes) -> None:
    """Background: extract candidate sticker images from a chat-export ZIP,
    vision-caption them, and persist as CharacterSticker rows. Idempotent
    (file_hash dedupe handled inside add_sticker)."""
    candidates = extract_sticker_candidates_from_zip(payload)
    if not candidates:
        return
    async with AsyncSessionLocal() as db:
        for _name, image_bytes, mime in candidates[:60]:  # cap to keep vision cost bounded
            try:
                await sticker_service.add_sticker(
                    db,
                    character_id=character_id,
                    image_bytes=image_bytes,
                    mime=mime,
                    source="auto",
                )
            except ValueError:
                continue
            except Exception:
                continue
        try:
            await db.commit()
        except Exception:
            await db.rollback()


@router.post("/{character_id}/sources/import-chat")
async def import_chat_source(
    character_id: str,
    request: Request,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
):
    """One-click import for WeChat / QQ chat exports (TXT / HTML / MHT / CSV / ZIP).
    Auto-detects the format, normalizes into uniform plain text, and creates a SourceFragment."""
    character = await _get_owned_character(db, user, character_id)
    data = await file.read()
    if not data:
        raise HTTPException(400, "empty file")
    if len(data) > _CHAT_IMPORT_MAX_BYTES:
        raise HTTPException(413, "file too large (max 50MB)")

    result = import_chat_export(file.filename, file.content_type, data)
    if not result.normalized_text.strip():
        raise HTTPException(
            422,
            "could not extract any messages from this file (try the WeChat / QQ export tutorial above)",
        )

    settings = get_settings()
    upload_dir = Path(settings.upload_dir) / str(character.id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "chat.txt").suffix or ".txt"
    stored_name = f"{uuid4()}{suffix}"
    stored_path = upload_dir / stored_name
    stored_path.write_bytes(data)

    source = CharacterSource(
        character_id=character.id,
        source_type=f"chat_{result.platform}",
        original_filename=file.filename,
        object_key=str(stored_path),
        mime_type=file.content_type,
        file_size=len(data),
        status="parsed",
        meta={
            "ingest_mode": "chat_import",
            "import": import_to_dict(result),
        },
    )
    db.add(source)
    await db.flush()

    moderation_result = await ModerationService(db).scan_source(
        result.normalized_text,
        source_id=source.id,
        user_id=user.id,
        character_id=character.id,
    )
    if moderation_result.get("decision") == "quarantine":
        source.status = "quarantined"

    fragment = SourceFragment(
        character_id=character.id,
        source_id=source.id,
        fragment_index=0,
        raw_text=result.normalized_text,
        clean_text=result.normalized_text,
        meta={"parser": f"chat_import_{result.platform}", "speakers": result.speakers},
    )
    db.add(fragment)
    await AuditService(db).log("source.import_chat", user.id, character.id, request)
    await db.commit()

    # Best-effort sticker auto-extraction (only ZIPs typically contain images).
    if (file.filename or "").lower().endswith(".zip") or (file.content_type and "zip" in file.content_type):
        background.add_task(_ingest_stickers_from_zip, character.id, data)

    return {
        "source_id": str(source.id),
        "status": source.status,
        "platform": result.platform,
        "message_count": result.message_count,
        "speakers": result.speakers,
        "notes": result.notes,
        "moderation": moderation_result,
    }


# ---------- background helpers ----------

async def _run_in_background(job_id: UUID, job_type: str, character_id: UUID, fn_name: str):
    """Re-open a fresh DB session to do work in BackgroundTasks."""
    async with AsyncSessionLocal() as db:
        job = await db.get(Job, job_id)
        if not job:
            return
        job.state = "running"
        await db.commit()
        try:
            if fn_name == "memory_chunks":
                result = await CharacterBuildService(db).build_memory_chunks(str(character_id))
            elif fn_name == "embeddings":
                result = await CharacterBuildService(db).embed_pending_chunks(str(character_id))
            elif fn_name == "entities":
                result = await EntityExtractionService(db).extract(str(character_id))
            elif fn_name == "events":
                result = await EventBuildService(db).build_events(str(character_id))
            elif fn_name == "preferences":
                result = await PreferenceExtractionService(db).extract(str(character_id))
            elif fn_name == "relationships":
                result = await RelationshipExtractionService(db).extract(str(character_id))
            elif fn_name == "archive_stale":
                result = await MemoryForgetService(db).archive_stale(str(character_id))
            elif fn_name == "decay_preview":
                result = await MemoryForgetService(db).preview_decay(str(character_id))
            elif fn_name == "build_all":
                # Orchestrated full pipeline: chunks → embed → (entities ‖
                # events ‖ preferences) → relationships → profile. Cross-
                # stage parallelism lives in build_pipeline.run_full_pipeline.
                result = await run_full_pipeline(str(character_id))
            elif fn_name == "rechunk":
                # Wipe chunks + LTM, then full rebuild. Used when migrating
                # a character to a new chunking strategy.
                result = await rechunk_pipeline(str(character_id), wipe_ltm=True)
            elif fn_name == "rechunk_soft":
                # Wipe chunks only, keep LTM rows. Faster but leaves dangling
                # evidence_chunk_ids on existing events/preferences.
                result = await rechunk_pipeline(str(character_id), wipe_ltm=False)
            elif fn_name == "profile":
                result = await CharacterProfileService(db).generate_profile(str(character_id))
            else:
                result = {"ok": False, "error": f"unknown job type: {fn_name}"}
            job = await db.get(Job, job_id)
            job.state = "done"
            job.progress = 100
            job.result = result
        except Exception as exc:
            job = await db.get(Job, job_id)
            if job:
                job.state = "failed"
                job.error = str(exc)
        finally:
            await db.commit()


async def _create_job(
    db: AsyncSession,
    user: User,
    character_id: UUID,
    job_type: str,
    background: BackgroundTasks,
    fn_name: str,
):
    job = Job(
        user_id=user.id,
        character_id=character_id,
        job_type=job_type,
        state="queued",
        progress=0,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    background.add_task(_run_in_background, job.id, job_type, character_id, fn_name)
    return {
        "job_id": str(job.id),
        "state": job.state,
        "job_type": job.job_type,
    }


@router.post("/{character_id}/build/memory-chunks")
async def build_memory_chunks(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return await _create_job(db, user, character.id, "memory_chunks", background, "memory_chunks")


@router.post("/{character_id}/build/embeddings")
async def build_embeddings(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    settings = await effective_settings(db)
    await BillingService(db).consume(
        user_id=user.id,
        action="build_embeddings",
        credits=settings.embedding_credits_per_chunk,
        character_id=character.id,
        reason="embedding job grant",
    )
    await db.commit()
    return await _create_job(db, user, character.id, "embeddings", background, "embeddings")


@router.post("/{character_id}/build/profile")
async def build_profile(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    settings = await effective_settings(db)
    await BillingService(db).consume(
        user_id=user.id,
        action="build_profile",
        credits=settings.profile_credits_per_build,
        character_id=character.id,
        reason="profile build",
    )
    await db.commit()
    return await _create_job(db, user, character.id, "profile", background, "profile")


@router.get("/{character_id}/profile")
async def get_profile(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return await CharacterProfileService(db).get_current_profile(str(character.id))


# ── Hybrid-memory build stages ──────────────────────────────────────────────

@router.post("/{character_id}/build/entities")
async def build_entities(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return await _create_job(db, user, character.id, "entities", background, "entities")


@router.post("/{character_id}/build/events")
async def build_events(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return await _create_job(db, user, character.id, "events", background, "events")


@router.post("/{character_id}/build/preferences")
async def build_preferences(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return await _create_job(db, user, character.id, "preferences", background, "preferences")


@router.post("/{character_id}/build/relationships")
async def build_relationships(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    character = await _get_owned_character(db, user, character_id)
    return await _create_job(db, user, character.id, "relationships", background, "relationships")


@router.get("/{character_id}/build/event-cluster-scores")
async def preview_event_cluster_scores(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    top_n: int = 50,
):
    """Diagnostic preview: cluster the chunks, score each cluster's
    importance (heuristic + vector outlier + size fit), return histogram
    + top-N clusters. No LLM calls, no DB writes — meant for tuning the
    `event_max_count` / `event_min_importance_score` thresholds before
    triggering a real `/build/events` run."""
    character = await _get_owned_character(db, user, character_id)
    return await EventBuildService(db).preview_cluster_scores(
        str(character.id), top_n=min(max(1, top_n), 500)
    )


@router.post("/{character_id}/build/archive-stale")
async def archive_stale_memory(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Walk this character's LTM and archive rows whose effective strength
    (raw_strength × time-decay) has fallen below forgetting_archive_floor.
    Safe to run on a cron — idempotent, only flips active→archived rows."""
    character = await _get_owned_character(db, user, character_id)
    return await _create_job(
        db, user, character.id, "archive_stale", background, "archive_stale"
    )


@router.get("/{character_id}/decay/preview")
async def decay_preview(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Synchronous read — shows raw + effective strength for a sample of
    LTM rows so admins can tune forgetting_half_life_days before triggering
    the actual archive sweep."""
    character = await _get_owned_character(db, user, character_id)
    return await MemoryForgetService(db).preview_decay(str(character.id))


@router.post("/{character_id}/build/all")
async def build_all(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Run the full hybrid-memory pipeline end-to-end as one job. Useful from
    admin tools and as a fresh-character fast path."""
    character = await _get_owned_character(db, user, character_id)
    return await _create_job(db, user, character.id, "build_all", background, "build_all")


@router.post("/{character_id}/build/rechunk")
async def rechunk_character(
    character_id: str,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    wipe_ltm: bool = True,
):
    """Wipe chunks (+ optionally LTM rows) and rebuild from scratch. Used
    when migrating a character to a new chunking strategy. wipe_ltm=False
    leaves events / preferences / relationships in place but their
    evidence_chunk_ids will dangle once the underlying chunks are
    rebuilt."""
    character = await _get_owned_character(db, user, character_id)
    fn = "rechunk" if wipe_ltm else "rechunk_soft"
    return await _create_job(db, user, character.id, fn, background, fn)
