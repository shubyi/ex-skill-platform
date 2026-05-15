"""WeChat ClawBot adapter via Tencent iLink Bot API.

Adapted from Hermes Agent's gateway/platforms/weixin.py (MIT, © Nous Research).
This is a slimmed implementation focused on text + media-aware events.

Inbound: long-poll `ilink/bot/getupdates`. Each WeChat config needs its own
asyncio task (see bot_task_manager). No webhook endpoint.

Outbound: HTTPS POST `ilink/bot/sendmessage`. Auth: ``Authorization: Bearer <token>``.

Authentication (token):
  Obtained via QR login with the bot service. For v1 the user logs in via the
  official Tencent CLI (`npx @tencent-weixin/openclaw-weixin-cli login`) and
  pastes the resulting `ilink_bot_token` into our admin UI. We persist it as
  the BotPlatformConfig.app_secret. (`app_id` is unused for this platform but
  kept non-empty because the unique constraint requires it; we use the bot's
  own user_id.)

Limits:
  - First cut: text only on outbound; inbound recognizes image/file/voice/video.
  - context_token tracking is omitted (works for stateless replies).
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from typing import Any, Awaitable, Callable, Optional

import httpx

from app.services.bot_adapter import Attachment, BotAdapter, NormalizedEvent, ReplyTarget


logger = logging.getLogger(__name__)


ILINK_BASE = "https://ilinkai.weixin.qq.com"
ILINK_APP_ID = "bot"
CHANNEL_VERSION = "2.2.0"
ILINK_APP_CLIENT_VERSION = (2 << 16) | (2 << 8) | 0

EP_GET_UPDATES = "ilink/bot/getupdates"
EP_SEND_MESSAGE = "ilink/bot/sendmessage"

LONG_POLL_TIMEOUT_S = 35
API_TIMEOUT_S = 15
RETRY_DELAY_S = 2
BACKOFF_DELAY_S = 30
SESSION_EXPIRED_ERRCODE = -14
RATE_LIMIT_ERRCODE = -2

ITEM_TEXT = 1
ITEM_IMAGE = 2
ITEM_VOICE = 3
ITEM_FILE = 4
ITEM_VIDEO = 5

MSG_TYPE_BOT = 2
MSG_STATE_FINISH = 2


def _headers(token: str | None) -> dict[str, str]:
    h = {
        "Content-Type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "iLink-App-Id": ILINK_APP_ID,
        "iLink-App-ClientVersion": str(ILINK_APP_CLIENT_VERSION),
    }
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _rand_client_id() -> str:
    return secrets.token_hex(8)


class WeChatClawBotAdapter(BotAdapter):
    platform = "wechat_clawbot"

    def __init__(self, app_id: str, token: str, base_url: str = ILINK_BASE) -> None:
        self.app_id = app_id  # bot's own user_id (just a label)
        self.token = token
        self.base_url = base_url.rstrip("/")
        self._sync_buf: str = ""

    # ------------------ webhook (unused — long-poll) ------------------

    async def verify_signature(self, headers, body_bytes):
        return True

    async def handle_challenge(self, body):
        return None

    # ------------------ low-level API ------------------

    async def _post(self, endpoint: str, payload: dict, *, timeout: float = API_TIMEOUT_S) -> dict:
        body = {**payload, "base_info": {"channel_version": CHANNEL_VERSION}}
        body_str = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        url = f"{self.base_url}/{endpoint}"
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, content=body_str.encode("utf-8"), headers=_headers(self.token))
            resp.raise_for_status()
            return resp.json()

    # ------------------ inbound ------------------

    async def parse_event(self, body: dict) -> NormalizedEvent | None:
        """Convert one iLink message dict into a NormalizedEvent.

        body is the raw `msgs[i]` element from getupdates, NOT a webhook
        envelope. (We override the dispatch path; long-poll loop calls this
        directly.)"""
        msg = body
        from_id = str(msg.get("from_user_id") or "")
        room_id = str(msg.get("room_id") or msg.get("chat_room_id") or "").strip()
        is_group = bool(room_id)
        kind = "group_message_at" if is_group else "private_message"

        text_parts: list[str] = []
        attachments: list[Attachment] = []
        for item in msg.get("item_list") or []:
            t = item.get("type")
            if t == ITEM_TEXT:
                txt = (item.get("text_item") or {}).get("text") or ""
                text_parts.append(txt)
            elif t == ITEM_IMAGE:
                img = item.get("image_item") or {}
                attachments.append(
                    Attachment(
                        kind="image",
                        url=img.get("url") or img.get("aes_key") or "",
                        mime="image/jpeg",
                    )
                )
            elif t == ITEM_VOICE:
                voi = item.get("voice_item") or {}
                attachments.append(
                    Attachment(kind="voice", url=voi.get("url") or "", size=voi.get("size"))
                )
            elif t == ITEM_FILE:
                fil = item.get("file_item") or {}
                attachments.append(
                    Attachment(
                        kind="file",
                        url=fil.get("url") or "",
                        name=fil.get("file_name"),
                        size=fil.get("file_size"),
                    )
                )
            elif t == ITEM_VIDEO:
                vid = item.get("video_item") or {}
                attachments.append(
                    Attachment(kind="video", url=vid.get("url") or "", size=vid.get("size"))
                )

        text = "".join(text_parts).strip()
        if not text and not attachments:
            return None

        return NormalizedEvent(
            platform=self.platform,
            kind=kind,
            external_user_id=from_id,
            text=text,
            raw_msg_id=str(msg.get("svr_id") or msg.get("msg_id") or ""),
            group_id=room_id or None,
            nickname=msg.get("from_user_name"),
            attachments=attachments,
            extra={"context_token": msg.get("context_token"), "raw": msg},
        )

    # ------------------ outbound ------------------

    async def send_text(self, target: ReplyTarget, text: str) -> None:
        if not text or not text.strip():
            return
        to = target.group_id or target.external_user_id
        ctx_token = (target.extra or {}).get("context_token")
        message: dict[str, Any] = {
            "from_user_id": "",
            "to_user_id": to,
            "client_id": _rand_client_id(),
            "message_type": MSG_TYPE_BOT,
            "message_state": MSG_STATE_FINISH,
            "item_list": [{"type": ITEM_TEXT, "text_item": {"text": text}}],
        }
        if ctx_token:
            message["context_token"] = ctx_token
        resp = await self._post(EP_SEND_MESSAGE, {"msg": message})
        if resp.get("errcode") and resp["errcode"] != 0:
            raise RuntimeError(f"wechat send error: {resp}")

    # ------------------ long-poll loop ------------------

    async def poll_loop(
        self,
        on_event: Callable[[NormalizedEvent], Awaitable[None]],
        stop_event: asyncio.Event,
    ) -> None:
        """Run long-poll loop until stop_event is set. Call on_event for each
        message received."""
        consecutive_failures = 0
        while not stop_event.is_set():
            try:
                resp = await self._post(
                    EP_GET_UPDATES,
                    {"get_updates_buf": self._sync_buf},
                    timeout=LONG_POLL_TIMEOUT_S + 5,
                )
                consecutive_failures = 0
                ret = resp.get("ret")
                if ret == SESSION_EXPIRED_ERRCODE:
                    logger.error("WeChat ClawBot %s: token expired, stopping poll", self.app_id[:8])
                    return
                if ret == RATE_LIMIT_ERRCODE:
                    logger.warning("WeChat ClawBot rate-limited, backing off %ds", BACKOFF_DELAY_S)
                    await asyncio.sleep(BACKOFF_DELAY_S)
                    continue
                self._sync_buf = resp.get("get_updates_buf") or self._sync_buf
                msgs = resp.get("msgs") or []
                for raw_msg in msgs:
                    event = await self.parse_event(raw_msg)
                    if event is None:
                        continue
                    asyncio.create_task(on_event(event))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                consecutive_failures += 1
                logger.warning(
                    "WeChat ClawBot %s poll error #%d: %s",
                    self.app_id[:8] if self.app_id else "?",
                    consecutive_failures,
                    exc,
                )
                delay = BACKOFF_DELAY_S if consecutive_failures >= 3 else RETRY_DELAY_S
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass
