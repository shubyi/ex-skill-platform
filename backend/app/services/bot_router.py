"""Route a normalized inbound bot event to the chat pipeline.

The character is determined by *which bot* the message arrived at
(`BotPlatformConfig.character_id`), not by user choice — each character has its
own QQ bot, so the bot's identity already implies the character.

Behavior:
- /help                 — show command list
- /bind <token>         — link this QQ openid to platform user (within one bot)
- otherwise             — chat with that character via existing ChatService
"""

from __future__ import annotations

import secrets
import string
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.postgres import AsyncSessionLocal
from app.models import (
    BotBinding,
    BotInviteToken,
    BotPlatformConfig,
    Character,
    Conversation,
    User,
)
from app.schemas.api import ChatMessageCreate
from app.services.bot_adapter import Attachment, BotAdapter, NormalizedEvent, ReplyTarget
from app.services.chat_service import ChatService


def _summarize_attachments(items: list[Attachment]) -> str:
    """Compact human-readable description so the LLM knows the user sent media."""
    if not items:
        return ""
    by_kind: dict[str, list[Attachment]] = {}
    for a in items:
        by_kind.setdefault(a.kind, []).append(a)
    parts: list[str] = []
    icon = {"image": "🖼", "file": "📎", "voice": "🎤", "video": "🎬"}
    label = {"image": "图片", "file": "文件", "voice": "语音", "video": "视频"}
    for kind in ("image", "voice", "video", "file"):
        items_k = by_kind.get(kind, [])
        if not items_k:
            continue
        names = [a.name or "" for a in items_k if a.name]
        suffix = ""
        if names:
            suffix = "（" + "、".join(n[:60] for n in names[:3]) + (
                f"，共 {len(items_k)}" if len(items_k) > 3 else ""
            ) + "）"
        parts.append(f"{icon.get(kind, '📦')} {len(items_k)} 个{label.get(kind, kind)}{suffix}")
    return "[用户发送了 " + " + ".join(parts) + "]"


HELP_TEXT = (
    "你正在和拾忆角色聊天 🌸\n"
    "首次使用：\n"
    "1️⃣ 网页登录 https://shiyi.shubyi.tech\n"
    "2️⃣ 进入「设置 → 我的机器人」生成绑定码\n"
    "3️⃣ 私聊我发送：/bind <绑定码>\n"
    "之后直接说话即可。\n\n"
    "命令：/help 查看帮助"
)


def _reply_target(event: NormalizedEvent) -> ReplyTarget:
    return ReplyTarget(
        platform=event.platform,
        kind="group" if event.kind == "group_message_at" else "private",
        external_user_id=event.external_user_id,
        group_id=event.group_id,
        raw_msg_id=event.raw_msg_id,
        extra=event.extra or {},
    )


async def _find_binding(
    db: AsyncSession, config_id: UUID, external_id: str
) -> BotBinding | None:
    res = await db.execute(
        select(BotBinding).where(
            BotBinding.config_id == config_id,
            BotBinding.external_id == external_id,
        )
    )
    return res.scalar_one_or_none()


async def _consume_invite_token(
    db: AsyncSession,
    raw_token: str,
    config: BotPlatformConfig,
    external_id: str,
) -> tuple[BotBinding | None, str]:
    token = raw_token.strip()
    invite = await db.get(BotInviteToken, token)
    if not invite:
        return None, "绑定码无效，请去网页重新生成。"
    now = datetime.now(timezone.utc)
    if invite.used_at is not None:
        return None, "这个绑定码已经被用过了。"
    expires_at = invite.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now:
        return None, "绑定码已过期。"

    existing = await _find_binding(db, config.id, external_id)
    if existing:
        existing.user_id = invite.user_id
        binding = existing
    else:
        binding = BotBinding(
            config_id=config.id,
            user_id=invite.user_id,
            external_id=external_id,
        )
        db.add(binding)
    invite.used_at = now
    invite.used_config_id = config.id
    invite.used_external_id = external_id
    await db.commit()
    return binding, "绑定成功 ✅"


async def _latest_conversation(
    db: AsyncSession, user_id: UUID, character_id: UUID
) -> Conversation | None:
    res = await db.execute(
        select(Conversation)
        .where(
            Conversation.user_id == user_id,
            Conversation.character_id == character_id,
            Conversation.status == "active",
        )
        .order_by(Conversation.updated_at.desc())
        .limit(1)
    )
    return res.scalar_one_or_none()


async def handle_event(
    adapter: BotAdapter, event: NormalizedEvent, config: BotPlatformConfig
) -> None:
    """Top-level entry. Owns its own DB session so it can run as fire-and-forget."""
    if event.kind == "ignored" or not event.external_user_id:
        return

    target = _reply_target(event)
    text = (event.text or "").strip()

    async with AsyncSessionLocal() as db:
        # Reload config in this session.
        config = await db.get(BotPlatformConfig, config.id)
        if config is None or not config.enabled:
            return

        if text.lower().startswith("/help"):
            await adapter.send_text(target, HELP_TEXT)
            return

        if text.lower().startswith("/bind"):
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                await adapter.send_text(target, "用法：/bind <绑定码>")
                return
            binding, msg = await _consume_invite_token(
                db, parts[1], config, event.external_user_id
            )
            if not binding:
                await adapter.send_text(target, msg)
                return
            character = await db.get(Character, config.character_id)
            char_name = character.display_name if character else "（未知）"
            await adapter.send_text(
                target, f"{msg}\n你正在和【{char_name}】对话，直接说话就可以了。"
            )
            return

        binding = await _find_binding(db, config.id, event.external_user_id)
        if not binding:
            await adapter.send_text(target, HELP_TEXT)
            return

        user = await db.get(User, binding.user_id)
        if not user or user.status != "active":
            await adapter.send_text(target, "你的平台账号不可用，请联系管理员。")
            return

        # Carry attachment info into the LLM prompt as a prefix.
        attach_summary = _summarize_attachments(event.attachments)
        if attach_summary:
            text = f"{attach_summary}\n{text}".strip() if text else attach_summary

        if not text:
            return

        character = await db.get(Character, config.character_id)
        if not character:
            await adapter.send_text(target, "这个机器人对应的角色已被删除。")
            return

        latest = await _latest_conversation(db, user.id, character.id)
        try:
            result = await ChatService(db).generate_reply(
                character_id=str(character.id),
                payload=ChatMessageCreate(
                    content=text,
                    conversation_id=str(latest.id) if latest else None,
                ),
                user=user,
            )
            reply_text = (result.get("content") or "").strip()
        except Exception as exc:
            await adapter.send_text(target, f"角色暂时无法回复（{exc}）。")
            return

        if not reply_text:
            return

        for chunk in _chunk(reply_text, 1500):
            await adapter.send_text(target, chunk)


def _chunk(text: str, size: int) -> list[str]:
    if len(text) <= size:
        return [text]
    return [text[i : i + size] for i in range(0, len(text), size)]


# --------- helpers used by the user-facing endpoints ---------

ALPHABET = string.ascii_letters + string.digits


def generate_invite_token() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(16))


def default_invite_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=10)
