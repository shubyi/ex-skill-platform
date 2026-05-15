"""Feishu / Lark adapter — webhook event-subscription mode.

Required config (per character):
  app_id (string)
  app_secret (string)
  verification_token (optional, validated when present)
  encrypt_key (optional; if set, expects encrypted payload — not yet handled)

Feishu webhook contract:
- POST <our base>/api/bot/feishu/webhook
- First-time setup sends `{"type":"url_verification","challenge":"..."}` →
  echo back `{"challenge":"..."}`.
- Real events arrive in v2 envelope: `{"schema":"2.0","header":{...},"event":{...}}`.
  Header carries `app_id` so we can route to the right BotPlatformConfig.

Inbound `im.message.receive_v1` payload essentials:
  event.sender.sender_id.open_id    -> external user id
  event.message.chat_type           -> "p2p" or "group"
  event.message.message_type        -> "text" | "image" | "file" | ...
  event.message.content             -> JSON string (e.g. {"text":"hi"})

Outbound: POST /open-apis/im/v1/messages?receive_id_type=open_id
  body { receive_id, msg_type, content } where content is JSON-string of payload
  Auth: Bearer <tenant_access_token>, refreshed via /auth/v3/tenant_access_token/internal
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from app.services.bot_adapter import Attachment, BotAdapter, NormalizedEvent, ReplyTarget


API_BASE = "https://open.feishu.cn"


class FeishuAdapter(BotAdapter):
    platform = "feishu"

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        verification_token: str | None = None,
        encrypt_key: str | None = None,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.verification_token = verification_token or None
        self.encrypt_key = encrypt_key or None
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._token_lock = asyncio.Lock()

    # ------------------ webhook auth ------------------

    async def verify_signature(self, headers: dict[str, str], body_bytes: bytes) -> bool:
        # If encryption is enabled in Feishu console, signature header is set.
        # For non-encrypted mode the only check is the in-body `token`.
        return True

    async def handle_challenge(self, body: dict) -> dict | None:
        # url_verification handshake
        if body.get("type") == "url_verification" and body.get("challenge"):
            if self.verification_token and body.get("token") and body["token"] != self.verification_token:
                return None
            return {"challenge": body["challenge"]}
        return None

    # ------------------ events ------------------

    async def parse_event(self, body: dict) -> NormalizedEvent | None:
        # v2 schema only.
        header = body.get("header") or {}
        event = body.get("event") or {}
        if body.get("schema") != "2.0" or not header or not event:
            return None
        if self.verification_token and header.get("token") and header["token"] != self.verification_token:
            return None
        if header.get("event_type") != "im.message.receive_v1":
            return NormalizedEvent(
                platform=self.platform,
                kind="ignored",
                external_user_id="",
                text="",
                extra={"event_type": header.get("event_type")},
            )

        sender = event.get("sender") or {}
        sender_id = (sender.get("sender_id") or {}).get("open_id") or ""
        message = event.get("message") or {}
        chat_type = message.get("chat_type") or "p2p"
        msg_type = message.get("message_type") or "text"
        content_raw = message.get("content") or "{}"
        try:
            content = json.loads(content_raw)
        except json.JSONDecodeError:
            content = {}

        text = ""
        attachments: list[Attachment] = []
        if msg_type == "text":
            text = (content.get("text") or "").strip()
            # Strip @bot mention markers like "@_user_1 hello"
            if event.get("message", {}).get("mentions"):
                # Feishu inserts "@_user_X" tokens — clean them out
                import re
                text = re.sub(r"@_user_\d+\s*", "", text).strip()
        elif msg_type == "image":
            attachments.append(
                Attachment(
                    kind="image",
                    url=content.get("image_key") or "",
                    name=content.get("image_key"),
                    mime="image/jpeg",
                )
            )
        elif msg_type == "file":
            attachments.append(
                Attachment(
                    kind="file",
                    url=content.get("file_key") or "",
                    name=content.get("file_name") or content.get("file_key"),
                    size=content.get("file_size"),
                )
            )
        elif msg_type == "audio":
            attachments.append(
                Attachment(
                    kind="voice",
                    url=content.get("file_key") or "",
                    name=content.get("file_name"),
                )
            )
        elif msg_type == "media":  # video
            attachments.append(
                Attachment(
                    kind="video",
                    url=content.get("file_key") or "",
                    name=content.get("file_name"),
                )
            )
        else:
            return NormalizedEvent(
                platform=self.platform,
                kind="ignored",
                external_user_id=sender_id,
                text="",
                extra={"message_type": msg_type},
            )

        kind = "private_message" if chat_type == "p2p" else "group_message_at"
        return NormalizedEvent(
            platform=self.platform,
            kind=kind,
            external_user_id=sender_id,
            text=text,
            raw_msg_id=message.get("message_id"),
            group_id=message.get("chat_id") if chat_type != "p2p" else None,
            attachments=attachments,
            extra={"chat_type": chat_type},
        )

    # ------------------ outbound ------------------

    async def _get_tenant_token(self) -> str:
        if self._token and self._token_exp - time.time() > 60:
            return self._token
        async with self._token_lock:
            if self._token and self._token_exp - time.time() > 60:
                return self._token
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{API_BASE}/open-apis/auth/v3/tenant_access_token/internal",
                    json={"app_id": self.app_id, "app_secret": self.app_secret},
                )
                resp.raise_for_status()
                data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(f"feishu token error: {data}")
            self._token = data["tenant_access_token"]
            self._token_exp = time.time() + int(data.get("expire", 7200))
            return self._token

    async def send_text(self, target: ReplyTarget, text: str) -> None:
        token = await self._get_tenant_token()
        if target.kind == "group":
            receive_id = target.group_id or target.external_user_id
            receive_id_type = "chat_id"
        else:
            receive_id = target.external_user_id
            receive_id_type = "open_id"
        body = {
            "receive_id": receive_id,
            "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{API_BASE}/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") not in (0, None):
                raise RuntimeError(f"feishu send error: {data}")
