"""Manage long-running per-config tasks (e.g. WeChat ClawBot long-poll).

Lifecycle:
- on app startup → `start_all()` scans enabled configs for poll-style platforms
- on config CRUD → `refresh_for_config(id)` stops + restarts that config's task
- on app shutdown → `stop_all()` cancels everything
"""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from sqlalchemy import select

from app.db.postgres import AsyncSessionLocal
from app.models import BotPlatformConfig
from app.services.bot_router import handle_event
from app.services.bot_wechat_clawbot import WeChatClawBotAdapter


logger = logging.getLogger(__name__)


_tasks: dict[UUID, asyncio.Task] = {}
_stop_events: dict[UUID, asyncio.Event] = {}


async def _run_wechat(config_id: UUID, app_id: str, token: str, stop_event: asyncio.Event) -> None:
    adapter = WeChatClawBotAdapter(app_id=app_id, token=token)

    async def on_event(event):
        # Reload config inside handler so we always have fresh character mapping
        async with AsyncSessionLocal() as db:
            cfg = await db.get(BotPlatformConfig, config_id)
            if cfg is None or not cfg.enabled:
                return
            await handle_event(adapter, event, cfg)

    try:
        await adapter.poll_loop(on_event, stop_event)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("wechat poll loop crashed for config %s", config_id)


def is_running(config_id: UUID) -> bool:
    t = _tasks.get(config_id)
    return t is not None and not t.done()


async def start_for_config(cfg: BotPlatformConfig) -> None:
    if cfg.platform != "wechat_clawbot":
        return
    if is_running(cfg.id):
        return
    if not cfg.enabled or not cfg.app_secret:
        return
    stop_event = asyncio.Event()
    _stop_events[cfg.id] = stop_event
    _tasks[cfg.id] = asyncio.create_task(
        _run_wechat(cfg.id, cfg.app_id, cfg.app_secret, stop_event),
        name=f"wechat-poll-{cfg.id}",
    )
    logger.info("started wechat poll task for config %s", cfg.id)


async def stop_for_config(config_id: UUID) -> None:
    stop_event = _stop_events.pop(config_id, None)
    task = _tasks.pop(config_id, None)
    if stop_event:
        stop_event.set()
    if task:
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
        logger.info("stopped wechat poll task for config %s", config_id)


async def refresh_for_config(config_id: UUID) -> None:
    """Stop existing task (if any), then re-start from current DB state."""
    await stop_for_config(config_id)
    async with AsyncSessionLocal() as db:
        cfg = await db.get(BotPlatformConfig, config_id)
        if cfg is not None:
            await start_for_config(cfg)


async def start_all() -> None:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(BotPlatformConfig).where(
                BotPlatformConfig.platform == "wechat_clawbot",
                BotPlatformConfig.enabled == True,  # noqa: E712
            )
        )
        for cfg in result.scalars().all():
            await start_for_config(cfg)


async def stop_all() -> None:
    for cid in list(_tasks.keys()):
        await stop_for_config(cid)
