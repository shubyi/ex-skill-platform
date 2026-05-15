"""Per-character sticker (表情包) library.

Stickers come from two paths:
- **manual**: user uploads via /characters/{id}/stickers
- **auto**: extracted from chat-export ZIPs during ingestion (image files
  the persona sent ≥ N times)

Either way each sticker gets vision-captioned (short_name + caption +
emotion tags) so the chat LLM can pick from a list and emit `[贴:名字]`
to "send" one.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import CharacterSticker
from app.services.llm_providers import get_registry


STICKER_TAG_RE = re.compile(r"\[贴[:：]\s*([^\]]{1,32}?)\s*\]")
STICKER_DIR_NAME = "stickers"
ALLOWED_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
MAX_STICKER_BYTES = 5 * 1024 * 1024


def stickers_root() -> Path:
    return Path(get_settings().chat_upload_dir) / STICKER_DIR_NAME


def sticker_dir_for(character_id: str | uuid.UUID) -> Path:
    p = stickers_root() / str(character_id)
    p.mkdir(parents=True, exist_ok=True)
    return p


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ext_for(mime: str | None) -> str:
    if not mime:
        return ".png"
    if mime == "image/jpeg":
        return ".jpg"
    if mime == "image/webp":
        return ".webp"
    if mime == "image/gif":
        return ".gif"
    return ".png"


async def caption_image_with_vision(image_bytes: bytes, mime: str) -> dict:
    """Ask the vision provider to describe a sticker. Returns
    {short_name, caption, emotion_tags}. Falls back to generic values on error.
    """
    registry = get_registry()
    provider = registry.get("mimo") or registry.get("openai")
    if not provider or not provider.configured:
        return {"short_name": "表情", "caption": "", "emotion_tags": []}
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime};base64,{b64}"
    sys = (
        "你是为聊天表情包打标签的助手。看一张图，用 JSON 返回："
        '{"short_name": "2-6 字中文短名（如 无奈/翻白眼/哈哈/委屈/拍桌）", '
        '"caption": "20 字以内描述这张表情的情绪/动作", '
        '"emotion_tags": ["开心","无奈"]} 之类的 1-3 个情绪标签。'
        "只输出 JSON，不要解释。"
    )
    messages = [
        {"role": "system", "content": sys},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "给这张表情包打标。"},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]
    settings = get_settings()
    try:
        resp = await provider.chat_completion(
            messages=messages,
            model=settings.vision_model or "mimo-vl-7b-rl-2507",
            temperature=0.2,
        )
        text = (resp["choices"][0]["message"]["content"] or "").strip()
    except Exception:
        return {"short_name": "表情", "caption": "", "emotion_tags": []}
    # Strip ``` fences if present
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except Exception:
        return {"short_name": "表情", "caption": text[:60], "emotion_tags": []}
    short = (data.get("short_name") or "表情").strip()[:16] or "表情"
    cap = (data.get("caption") or "").strip()[:120]
    tags = data.get("emotion_tags") or []
    if not isinstance(tags, list):
        tags = []
    tags = [str(t).strip()[:16] for t in tags if str(t).strip()][:5]
    return {"short_name": short, "caption": cap, "emotion_tags": tags}


async def _ensure_unique_short_name(
    db: AsyncSession, character_id: uuid.UUID, base: str
) -> str:
    """If short_name already taken on this character, append (2), (3)..."""
    candidate = base
    n = 1
    while True:
        existing = await db.execute(
            select(CharacterSticker.id).where(
                CharacterSticker.character_id == character_id,
                CharacterSticker.short_name == candidate,
            )
        )
        if not existing.first():
            return candidate
        n += 1
        candidate = f"{base}{n}"
        if n > 50:  # safety
            return f"{base}-{uuid.uuid4().hex[:4]}"


async def add_sticker(
    db: AsyncSession,
    character_id: uuid.UUID,
    image_bytes: bytes,
    mime: str,
    source: str = "manual",
    short_name: str | None = None,
    caption: str | None = None,
    emotion_tags: list[str] | None = None,
) -> tuple[CharacterSticker, bool]:
    """Persist a sticker. Returns (row, created). If a sticker with the same
    file hash already exists for this character, returns the existing row with
    created=False (idempotent dedupe)."""
    if mime not in ALLOWED_MIMES:
        raise ValueError(f"unsupported mime {mime}")
    if len(image_bytes) > MAX_STICKER_BYTES:
        raise ValueError(
            f"sticker too large (max {MAX_STICKER_BYTES // 1024 // 1024}MB)"
        )
    h = hash_bytes(image_bytes)
    # Dedupe within character
    existing = await db.execute(
        select(CharacterSticker).where(
            CharacterSticker.character_id == character_id,
            CharacterSticker.file_hash == h,
        )
    )
    row = existing.scalar_one_or_none()
    if row is not None:
        return row, False

    if not (short_name and caption):
        meta = await caption_image_with_vision(image_bytes, mime)
        short_name = short_name or meta["short_name"]
        caption = caption or meta["caption"]
        if not emotion_tags:
            emotion_tags = meta["emotion_tags"]

    short_name = (short_name or "表情").strip()[:16] or "表情"
    short_name = await _ensure_unique_short_name(db, character_id, short_name)

    folder = sticker_dir_for(character_id)
    fname = f"{h}{_ext_for(mime)}"
    path = folder / fname
    path.write_bytes(image_bytes)

    sticker = CharacterSticker(
        character_id=character_id,
        file_path=str(path),
        file_hash=h,
        mime=mime,
        size=len(image_bytes),
        short_name=short_name,
        caption=caption or "",
        emotion_tags=emotion_tags or [],
        source=source,
    )
    db.add(sticker)
    await db.flush()
    return sticker, True


def relative_url_for(sticker: CharacterSticker) -> str:
    """Server-relative URL — prepend /api in caller as needed.
    Handed to chat_uploads.sign_path for signed delivery."""
    name = Path(sticker.file_path).name
    return f"/api/chat/stickers/{sticker.character_id}/{name}"


async def list_stickers(
    db: AsyncSession, character_id: uuid.UUID
) -> list[CharacterSticker]:
    res = await db.execute(
        select(CharacterSticker)
        .where(CharacterSticker.character_id == character_id)
        .order_by(CharacterSticker.use_count.desc(), CharacterSticker.created_at.desc())
    )
    return list(res.scalars().all())


async def stickers_for_prompt(
    db: AsyncSession, character_id: uuid.UUID, limit: int = 20
) -> list[CharacterSticker]:
    """Top stickers to expose to the LLM in the system prompt."""
    res = await db.execute(
        select(CharacterSticker)
        .where(CharacterSticker.character_id == character_id)
        .order_by(CharacterSticker.use_count.desc(), CharacterSticker.created_at.desc())
        .limit(limit)
    )
    return list(res.scalars().all())


def find_tag_short_names(text: str) -> list[str]:
    """Return list of short_names referenced in a string via [贴:xxx] tags
    in order of appearance. Whitespace + full-width colon variants tolerated."""
    return [m.group(1).strip() for m in STICKER_TAG_RE.finditer(text or "")]


async def resolve_tags(
    db: AsyncSession, character_id: uuid.UUID, text: str
) -> dict[str, dict]:
    """Map referenced short_names → {sticker_id, short_name, caption, url}.
    Caller is responsible for sign_path on the URL."""
    names = find_tag_short_names(text)
    if not names:
        return {}
    res = await db.execute(
        select(CharacterSticker).where(
            CharacterSticker.character_id == character_id,
            CharacterSticker.short_name.in_(list(set(names))),
        )
    )
    out: dict[str, dict] = {}
    for s in res.scalars().all():
        out[s.short_name] = {
            "sticker_id": str(s.id),
            "short_name": s.short_name,
            "caption": s.caption or "",
            "rel_url": relative_url_for(s),
        }
    return out


async def bump_use_counts(
    db: AsyncSession, character_id: uuid.UUID, short_names: Iterable[str]
) -> None:
    names = [n for n in short_names if n]
    if not names:
        return
    rows = await db.execute(
        select(CharacterSticker).where(
            CharacterSticker.character_id == character_id,
            CharacterSticker.short_name.in_(list(set(names))),
        )
    )
    for s in rows.scalars().all():
        s.use_count = (s.use_count or 0) + names.count(s.short_name)


def render_sticker_block(stickers: list[CharacterSticker]) -> str:
    """Render the list as a system-prompt block."""
    if not stickers:
        return ""
    lines = ["[可用表情包]"]
    lines.append(
        "你身上有以下表情包。当语境合适时（情绪强烈、需要打趣、聊天节奏轻松），"
        "用 `[贴:名字]` 单独发送一个表情，独占一行，不要塞在句子中间。"
        "禁止编造没有出现在下面这份清单里的表情名。"
    )
    for s in stickers:
        cap = (s.caption or "").strip()
        if cap:
            lines.append(f"- [贴:{s.short_name}] {cap}")
        else:
            lines.append(f"- [贴:{s.short_name}]")
    return "\n".join(lines)
