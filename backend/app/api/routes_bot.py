"""Bot endpoints — webhook receiver, per-character bot config, user binding."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import (
    BotBinding,
    BotInviteToken,
    BotPlatformConfig,
    Character,
    User,
)
from app.services import bot_task_manager
from app.services.bot_dingtalk import DingtalkAdapter
from app.services.bot_feishu import FeishuAdapter
from app.services.bot_qq_official import QQOfficialAdapter
from app.services.bot_router import (
    default_invite_expiry,
    generate_invite_token,
    handle_event,
)


SUPPORTED_PLATFORMS = {"qq_official", "wechat_clawbot", "feishu", "dingtalk"}


router = APIRouter(tags=["bot"])


# ============================ webhook ============================


# In-process cache keyed by app_id. Bust on config update/delete.
_QQ_ADAPTER_CACHE: dict[str, QQOfficialAdapter] = {}


def _build_adapter(cfg: BotPlatformConfig) -> QQOfficialAdapter:
    return QQOfficialAdapter(
        app_id=cfg.app_id, app_secret=cfg.app_secret, sandbox=cfg.sandbox
    )


async def _config_for_app_id(db: AsyncSession, app_id: str) -> BotPlatformConfig | None:
    res = await db.execute(
        select(BotPlatformConfig).where(
            BotPlatformConfig.platform == "qq_official",
            BotPlatformConfig.app_id == app_id,
            BotPlatformConfig.enabled == True,  # noqa: E712
        )
    )
    return res.scalar_one_or_none()


@router.post("/bot/qq/webhook")
async def qq_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    body_bytes = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    app_id = headers.get("x-bot-appid") or headers.get("X-Bot-Appid")
    if not app_id:
        raise HTTPException(400, "missing X-Bot-Appid header")

    cfg = await _config_for_app_id(db, app_id)
    if cfg is None:
        raise HTTPException(404, f"no enabled bot for AppID {app_id}")

    adapter = _QQ_ADAPTER_CACHE.get(app_id)
    if adapter is None or adapter.app_secret != cfg.app_secret or adapter.sandbox != cfg.sandbox:
        adapter = _build_adapter(cfg)
        _QQ_ADAPTER_CACHE[app_id] = adapter

    try:
        body = json.loads(body_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(400, "invalid json")

    challenge_resp = await adapter.handle_challenge(body)
    if challenge_resp is not None:
        return challenge_resp

    if not await adapter.verify_signature(headers, body_bytes):
        raise HTTPException(401, "signature invalid")

    event = await adapter.parse_event(body)
    if event is None:
        return {"ok": True}

    asyncio.create_task(handle_event(adapter, event, cfg))
    return {"ok": True}


# ============================ per-character bot config ============================


class BotConfigUpdate(BaseModel):
    app_id: str = Field(min_length=1, max_length=128)
    app_secret: str | None = Field(default=None, max_length=255)  # None = keep existing
    sandbox: bool = False
    enabled: bool = True


def _serialize_config(cfg: BotPlatformConfig) -> dict:
    return {
        "id": str(cfg.id),
        "character_id": str(cfg.character_id),
        "platform": cfg.platform,
        "app_id": cfg.app_id,
        "app_secret_preview": (
            f"{'•' * max(0, len(cfg.app_secret) - 4)}{cfg.app_secret[-4:]}"
            if cfg.app_secret
            else ""
        ),
        "sandbox": cfg.sandbox,
        "enabled": cfg.enabled,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }


async def _check_character_owner(
    db: AsyncSession, character_id: str, user: User
) -> Character:
    try:
        cid = UUID(character_id)
    except ValueError:
        raise HTTPException(400, "invalid character id")
    ch = await db.get(Character, cid)
    if not ch:
        raise HTTPException(404, "character not found")
    if ch.user_id != user.id and user.role != "admin":
        raise HTTPException(403, "not your character")
    return ch


@router.get("/characters/{character_id}/bot")
async def list_character_bots(
    character_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    ch = await _check_character_owner(db, character_id, user)
    res = await db.execute(
        select(BotPlatformConfig).where(BotPlatformConfig.character_id == ch.id)
    )
    return [_serialize_config(c) for c in res.scalars().all()]


@router.put("/characters/{character_id}/bot/{platform}")
async def upsert_character_bot(
    character_id: str,
    platform: str,
    payload: BotConfigUpdate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if platform not in SUPPORTED_PLATFORMS:
        raise HTTPException(400, "unsupported platform")
    ch = await _check_character_owner(db, character_id, user)

    res = await db.execute(
        select(BotPlatformConfig).where(
            BotPlatformConfig.character_id == ch.id,
            BotPlatformConfig.platform == platform,
        )
    )
    cfg = res.scalar_one_or_none()

    # Clash check FIRST (avoids triggering autoflush on a half-built row).
    clash_res = await db.execute(
        select(BotPlatformConfig).where(
            BotPlatformConfig.platform == platform,
            BotPlatformConfig.app_id == payload.app_id,
        )
    )
    for existing_cfg in clash_res.scalars().all():
        if cfg is None or existing_cfg.id != cfg.id:
            raise HTTPException(409, f"AppID {payload.app_id} 已被其他角色绑定")

    if cfg is None:
        if not payload.app_secret:
            raise HTTPException(400, "app_secret required when creating a new config")
        cfg = BotPlatformConfig(
            character_id=ch.id,
            platform=platform,
            app_id=payload.app_id,
            app_secret=payload.app_secret,
        )
        db.add(cfg)
    else:
        cfg.app_id = payload.app_id
        if payload.app_secret:
            cfg.app_secret = payload.app_secret
    cfg.sandbox = payload.sandbox
    cfg.enabled = payload.enabled
    await db.commit()
    await db.refresh(cfg)
    _QQ_ADAPTER_CACHE.pop(cfg.app_id, None)
    if cfg.platform == "wechat_clawbot":
        # restart long-poll task with new credentials
        import asyncio
        asyncio.create_task(bot_task_manager.refresh_for_config(cfg.id))
    return _serialize_config(cfg)


@router.delete(
    "/characters/{character_id}/bot/{platform}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_character_bot(
    character_id: str,
    platform: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    ch = await _check_character_owner(db, character_id, user)
    res = await db.execute(
        select(BotPlatformConfig).where(
            BotPlatformConfig.character_id == ch.id,
            BotPlatformConfig.platform == platform,
        )
    )
    cfg = res.scalar_one_or_none()
    if cfg is None:
        return
    _QQ_ADAPTER_CACHE.pop(cfg.app_id, None)
    if cfg.platform == "wechat_clawbot":
        import asyncio
        asyncio.create_task(bot_task_manager.stop_for_config(cfg.id))
    await db.execute(delete(BotPlatformConfig).where(BotPlatformConfig.id == cfg.id))
    await db.commit()


# ============================ user: bindings + tokens ============================


@router.post("/me/bot/invite-token")
async def create_invite_token(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    token_str = generate_invite_token()
    expires = default_invite_expiry()
    db.add(
        BotInviteToken(
            token=token_str,
            user_id=user.id,
            expires_at=expires,
        )
    )
    await db.commit()
    return {
        "token": token_str,
        "expires_at": expires.isoformat(),
        "instructions": (
            "私聊任意角色机器人发送：/bind " + token_str + "  （10 分钟内有效，单次使用）"
        ),
    }


@router.get("/me/bot/bindings")
async def list_bindings(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    res = await db.execute(
        select(BotBinding)
        .where(BotBinding.user_id == user.id)
        .order_by(BotBinding.created_at.desc())
    )
    rows = res.scalars().all()
    config_ids = {b.config_id for b in rows}
    configs: dict[UUID, BotPlatformConfig] = {}
    if config_ids:
        cfgs = await db.execute(
            select(BotPlatformConfig).where(BotPlatformConfig.id.in_(config_ids))
        )
        for c in cfgs.scalars().all():
            configs[c.id] = c
    char_ids = {c.character_id for c in configs.values()}
    char_map: dict[UUID, str] = {}
    if char_ids:
        chars = await db.execute(select(Character).where(Character.id.in_(char_ids)))
        for ch in chars.scalars().all():
            char_map[ch.id] = ch.display_name
    return [
        {
            "id": str(b.id),
            "platform": configs.get(b.config_id).platform if configs.get(b.config_id) else None,
            "character_id": str(configs[b.config_id].character_id) if b.config_id in configs else None,
            "character_name": char_map.get(configs[b.config_id].character_id)
            if b.config_id in configs
            else None,
            "external_id": b.external_id,
            "nickname": b.nickname,
            "created_at": b.created_at.isoformat() if b.created_at else None,
        }
        for b in rows
    ]


@router.delete("/me/bot/bindings/{binding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_binding(
    binding_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        bid = UUID(binding_id)
    except ValueError:
        raise HTTPException(400, "invalid id")
    b = await db.get(BotBinding, bid)
    if not b or b.user_id != user.id:
        raise HTTPException(404, "binding not found")
    await db.delete(b)
    await db.commit()


# ============================ feishu webhook ============================


_FEISHU_CACHE: dict[str, FeishuAdapter] = {}


@router.post("/bot/feishu/webhook/{config_id}")
async def feishu_webhook(
    config_id: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        cid = UUID(config_id)
    except ValueError:
        raise HTTPException(404, "config not found")
    cfg = await db.get(BotPlatformConfig, cid)
    if not cfg or cfg.platform != "feishu" or not cfg.enabled:
        raise HTTPException(404, "feishu bot not configured")

    extra = cfg.extra or {}
    cache_key = f"{cfg.app_id}:{cfg.app_secret}"
    adapter = _FEISHU_CACHE.get(cache_key)
    if adapter is None:
        adapter = FeishuAdapter(
            app_id=cfg.app_id,
            app_secret=cfg.app_secret,
            verification_token=extra.get("verification_token"),
            encrypt_key=extra.get("encrypt_key"),
        )
        _FEISHU_CACHE.clear()
        _FEISHU_CACHE[cache_key] = adapter

    body_bytes = await request.body()
    try:
        body = json.loads(body_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(400, "invalid json")

    challenge_resp = await adapter.handle_challenge(body)
    if challenge_resp is not None:
        return challenge_resp

    event = await adapter.parse_event(body)
    if event is None:
        return {"ok": True}

    import asyncio as _asyncio
    _asyncio.create_task(handle_event(adapter, event, cfg))
    return {"ok": True}


# ============================ dingtalk webhook ============================


_DING_CACHE: dict[str, DingtalkAdapter] = {}


@router.post("/bot/dingtalk/webhook/{config_id}")
async def dingtalk_webhook(
    config_id: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        cid = UUID(config_id)
    except ValueError:
        raise HTTPException(404, "config not found")
    cfg = await db.get(BotPlatformConfig, cid)
    if not cfg or cfg.platform != "dingtalk" or not cfg.enabled:
        raise HTTPException(404, "dingtalk bot not configured")

    cache_key = f"{cfg.app_id}:{cfg.app_secret}"
    adapter = _DING_CACHE.get(cache_key)
    if adapter is None:
        adapter = DingtalkAdapter(app_id=cfg.app_id, app_secret=cfg.app_secret)
        _DING_CACHE.clear()
        _DING_CACHE[cache_key] = adapter

    body_bytes = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}

    if not await adapter.verify_signature(headers, body_bytes):
        raise HTTPException(401, "signature invalid")

    try:
        body = json.loads(body_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(400, "invalid json")

    event = await adapter.parse_event(body)
    if event is None:
        return {"ok": True}

    import asyncio as _asyncio
    _asyncio.create_task(handle_event(adapter, event, cfg))
    return {"ok": True}
