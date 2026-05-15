"""QQ 官方机器人 (q.qq.com) adapter.

Webhook auth: ED25519. Bot secret is *expanded* to a 32-byte ed25519 seed by
repeating then truncating the secret bytes.

API base:
- production:  https://api.sgroup.qq.com
- sandbox:     https://sandbox.api.sgroup.qq.com

Headers: Authorization: QQBot <access_token>
Token endpoint: POST https://bots.qq.com/app/getAppAccessToken {appId, clientSecret}
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from nacl.signing import SigningKey

from app.services.bot_adapter import Attachment, BotAdapter, NormalizedEvent, ReplyTarget


PROD_API_BASE = "https://api.sgroup.qq.com"
SANDBOX_API_BASE = "https://sandbox.api.sgroup.qq.com"
TOKEN_ENDPOINT = "https://bots.qq.com/app/getAppAccessToken"

# Op codes per official docs
OP_DISPATCH = 0
OP_CALLBACK_VERIFY = 13


def _expand_to_seed(secret: str) -> bytes:
    """ED25519 needs exactly 32 bytes of seed. The platform expands the
    bot secret by repeating it until >= 32 bytes, then truncating."""
    b = secret.encode("utf-8")
    while len(b) < 32:
        b = b + b
    return b[:32]


class QQOfficialAdapter(BotAdapter):
    platform = "qq_official"

    def __init__(self, app_id: str, app_secret: str, sandbox: bool = False) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.sandbox = sandbox
        self.api_base = SANDBOX_API_BASE if sandbox else PROD_API_BASE
        self._signing_key = SigningKey(_expand_to_seed(app_secret))
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._token_lock = asyncio.Lock()

    # ------------------ webhook auth ------------------

    async def verify_signature(self, headers: dict[str, str], body_bytes: bytes) -> bool:
        # QQ sends X-Signature-Ed25519 (hex) and X-Signature-Timestamp.
        # Message to verify = timestamp + body
        sig_hex = headers.get("x-signature-ed25519") or headers.get("X-Signature-Ed25519")
        ts = headers.get("x-signature-timestamp") or headers.get("X-Signature-Timestamp")
        if not sig_hex or not ts:
            return False
        try:
            signature = bytes.fromhex(sig_hex)
        except ValueError:
            return False
        msg = ts.encode("utf-8") + body_bytes
        try:
            self._signing_key.verify_key.verify(msg, signature)
            return True
        except Exception:
            return False

    async def handle_challenge(self, body: dict) -> dict | None:
        if body.get("op") != OP_CALLBACK_VERIFY:
            return None
        d = body.get("d") or {}
        plain_token = d.get("plain_token") or ""
        event_ts = d.get("event_ts") or ""
        msg = (event_ts + plain_token).encode("utf-8")
        signed = self._signing_key.sign(msg)
        return {"plain_token": plain_token, "signature": signed.signature.hex()}

    # ------------------ events ------------------

    async def parse_event(self, body: dict) -> NormalizedEvent | None:
        if body.get("op") != OP_DISPATCH:
            return None
        t = body.get("t") or ""
        d = body.get("d") or {}
        if t == "C2C_MESSAGE_CREATE":
            author = d.get("author") or {}
            return NormalizedEvent(
                platform=self.platform,
                kind="private_message",
                external_user_id=author.get("user_openid") or author.get("id") or "",
                text=(d.get("content") or "").strip(),
                raw_msg_id=d.get("id"),
                nickname=None,
                attachments=_qq_attachments(d.get("attachments") or []),
                extra={"timestamp": d.get("timestamp")},
            )
        if t == "GROUP_AT_MESSAGE_CREATE":
            author = d.get("author") or {}
            return NormalizedEvent(
                platform=self.platform,
                kind="group_message_at",
                external_user_id=author.get("member_openid") or author.get("id") or "",
                text=_strip_at_prefix(d.get("content") or ""),
                raw_msg_id=d.get("id"),
                group_id=d.get("group_openid"),
                attachments=_qq_attachments(d.get("attachments") or []),
                extra={"timestamp": d.get("timestamp")},
            )
        # Other events (FRIEND_ADD, GROUP_ADD_ROBOT, etc.) — surface as ignored.
        return NormalizedEvent(
            platform=self.platform,
            kind="ignored",
            external_user_id="",
            text="",
            extra={"event": t, "data": d},
        )

    # ------------------ outbound ------------------

    async def _get_access_token(self) -> str:
        # 60-second early refresh window per docs.
        if self._token and self._token_exp - time.time() > 60:
            return self._token
        async with self._token_lock:
            if self._token and self._token_exp - time.time() > 60:
                return self._token
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    TOKEN_ENDPOINT,
                    json={"appId": self.app_id, "clientSecret": self.app_secret},
                )
                resp.raise_for_status()
                data = resp.json()
            self._token = data["access_token"]
            self._token_exp = time.time() + int(data.get("expires_in", 7200))
            return self._token

    async def send_text(self, target: ReplyTarget, text: str) -> None:
        token = await self._get_access_token()
        if target.kind == "private":
            path = f"/v2/users/{target.external_user_id}/messages"
        elif target.kind == "group":
            if not target.group_id:
                raise ValueError("group target requires group_id")
            path = f"/v2/groups/{target.group_id}/messages"
        else:
            raise ValueError(f"unknown reply kind: {target.kind}")
        body: dict[str, Any] = {"msg_type": 0, "content": text}
        if target.raw_msg_id:
            body["msg_id"] = target.raw_msg_id  # passive reply — no quota cost
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.api_base}{path}",
                headers={"Authorization": f"QQBot {token}", "Content-Type": "application/json"},
                json=body,
            )
            # Bubble up upstream failure so callers can log it.
            resp.raise_for_status()


def _strip_at_prefix(text: str) -> str:
    # Group @ messages arrive as "<@!12345> 你好" — strip the mention.
    import re

    return re.sub(r"^<@![^>]+>\s*", "", text or "").strip()


def _qq_attachments(raw: list[dict]) -> list[Attachment]:
    out: list[Attachment] = []
    for a in raw:
        ct = (a.get("content_type") or "").lower()
        url = a.get("url")
        if not url:
            continue
        if ct.startswith("image/"):
            kind = "image"
        elif ct.startswith("audio/") or ct.startswith("voice/"):
            kind = "voice"
        elif ct.startswith("video/"):
            kind = "video"
        else:
            kind = "file"
        out.append(
            Attachment(
                kind=kind,
                url=url,
                name=a.get("filename"),
                size=a.get("size"),
                mime=a.get("content_type"),
            )
        )
    return out
