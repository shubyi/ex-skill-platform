"""DingTalk adapter — outgoing webhook (group @bot) mode.

Required config (per character):
  app_id (= bot's webhook URL identifier; we surface our own URL containing
          the BotPlatformConfig.id so DingTalk can route here without us
          having to identify by AppKey)
  app_secret (the bot's signing secret — used to verify HMAC-SHA256 sign)

Inbound contract (DingTalk outgoing webhook):
  POST our_url
  Headers: timestamp, sign
  Body:
    {
      "msgtype": "text" | "richText" | ...,
      "text": {"content": "..."},
      "msgId": "...",
      "conversationType": "1" (private) | "2" (group),
      "conversationId": "...",
      "senderId": "$:LWCP_v1:$...",
      "senderNick": "...",
      "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=...",
      "sessionWebhookExpiredTime": ...
    }

  sign = base64( HMAC-SHA256(key=app_secret, msg=timestamp + "\\n" + app_secret) )

Outbound: POST sessionWebhook with body {msgtype, text/markdown, at}

Limits: outgoing webhook reply only supports text/markdown — no image upload back.
Group only by default; private chat requires 企业内部应用 + Stream Mode (TODO).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from typing import Any

import httpx

from app.services.bot_adapter import Attachment, BotAdapter, NormalizedEvent, ReplyTarget


class DingtalkAdapter(BotAdapter):
    platform = "dingtalk"

    def __init__(self, app_id: str, app_secret: str) -> None:
        # app_id is just an identifier label — DingTalk groups don't expose it
        # in the inbound payload. We rely on the URL path /webhook/{config_id}.
        self.app_id = app_id
        self.app_secret = app_secret

    # ------------------ webhook auth ------------------

    async def verify_signature(self, headers: dict[str, str], body_bytes: bytes) -> bool:
        ts = headers.get("timestamp") or headers.get("Timestamp")
        sig = headers.get("sign") or headers.get("Sign")
        if not ts or not sig:
            return False
        msg = f"{ts}\n{self.app_secret}".encode("utf-8")
        digest = hmac.new(self.app_secret.encode("utf-8"), msg, hashlib.sha256).digest()
        expected = base64.b64encode(digest).decode("utf-8")
        return hmac.compare_digest(expected, sig)

    async def handle_challenge(self, body: dict) -> dict | None:
        # DingTalk has no separate URL handshake.
        return None

    # ------------------ events ------------------

    async def parse_event(self, body: dict) -> NormalizedEvent | None:
        msgtype = body.get("msgtype") or ""
        chat_type = "group" if str(body.get("conversationType")) == "2" else "p2p"
        sender_id = body.get("senderId") or body.get("senderStaffId") or ""
        msg_id = body.get("msgId")
        session_webhook = body.get("sessionWebhook")

        text = ""
        attachments: list[Attachment] = []

        if msgtype == "text":
            text = (body.get("text") or {}).get("content", "")
            text = re.sub(r"^@\S+\s*", "", text or "").strip()
        elif msgtype == "picture":
            pic = body.get("content") or body.get("picture") or {}
            url = pic.get("downloadCode") or pic.get("url") or ""
            if url:
                attachments.append(Attachment(kind="image", url=url, mime="image/jpeg"))
        elif msgtype == "richText":
            # DingTalk richText: list of {text, type:"image"} segments
            segs = (body.get("richText") or {}).get("richText") or []
            text_parts = []
            for s in segs:
                if isinstance(s, dict):
                    if s.get("type") == "image" and s.get("downloadCode"):
                        attachments.append(
                            Attachment(kind="image", url=s["downloadCode"], mime="image/jpeg")
                        )
                    elif s.get("text"):
                        text_parts.append(s["text"])
            text = " ".join(text_parts).strip()
        elif msgtype == "file":
            f = body.get("content") or {}
            attachments.append(
                Attachment(
                    kind="file",
                    url=f.get("downloadCode") or "",
                    name=f.get("fileName"),
                    size=f.get("fileSize"),
                )
            )
        elif msgtype == "audio":
            a = body.get("content") or {}
            attachments.append(Attachment(kind="voice", url=a.get("downloadCode") or ""))
        else:
            return NormalizedEvent(
                platform=self.platform,
                kind="ignored",
                external_user_id=sender_id,
                text="",
                extra={"msgtype": msgtype},
            )

        kind = "private_message" if chat_type == "p2p" else "group_message_at"
        extra = {"session_webhook": session_webhook, "expires": body.get("sessionWebhookExpiredTime")}
        return NormalizedEvent(
            platform=self.platform,
            kind=kind,
            external_user_id=sender_id,
            text=text,
            raw_msg_id=str(msg_id) if msg_id else None,
            group_id=body.get("conversationId") if chat_type == "group" else None,
            nickname=body.get("senderNick"),
            attachments=attachments,
            extra=extra,
        )

    # ------------------ outbound ------------------

    async def send_text(self, target: ReplyTarget, text: str) -> None:
        session_webhook = (target.extra or {}).get("session_webhook")
        if not session_webhook:
            raise RuntimeError("dingtalk reply requires session_webhook from inbound event")
        body: dict[str, Any] = {"msgtype": "text", "text": {"content": text}}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(session_webhook, json=body)
            resp.raise_for_status()
            try:
                data = resp.json()
            except Exception:
                data = {}
            if data.get("errcode") and data["errcode"] != 0:
                raise RuntimeError(f"dingtalk send error: {data}")
