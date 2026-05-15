"""Generic bot adapter base + event normalization.

Each platform implements:
- verify_signature(headers, body) -> bool                # protect webhook
- handle_challenge(body) -> dict | None                  # respond to verification
- parse_event(body) -> NormalizedEvent | None            # convert to common shape
- send_text(reply_target, text, *, msg_id=None) -> None  # push reply

NormalizedEvent makes downstream chat routing platform-agnostic.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Attachment:
    """Generic media attachment carried in a bot event."""
    kind: str  # "image" | "file" | "voice" | "video"
    url: str  # downloadable URL (may be temporary / require auth header)
    name: str | None = None  # filename if known
    size: int | None = None  # bytes if known
    mime: str | None = None  # mime type if known


@dataclass
class NormalizedEvent:
    platform: str  # "qq_official" | "wechat_clawbot" | "feishu" | "dingtalk" | ...
    kind: str  # "private_message" | "group_message_at" | "ignored"
    external_user_id: str
    text: str
    raw_msg_id: str | None = None
    group_id: str | None = None
    nickname: str | None = None
    attachments: list[Attachment] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


@dataclass
class ReplyTarget:
    platform: str
    kind: str  # "private" | "group"
    external_user_id: str
    group_id: str | None = None
    raw_msg_id: str | None = None
    extra: dict = field(default_factory=dict)  # platform-specific reply ctx


class BotAdapter:
    platform: str = "abstract"

    async def verify_signature(self, headers: dict[str, str], body_bytes: bytes) -> bool:
        raise NotImplementedError

    async def handle_challenge(self, body: dict) -> dict | None:
        """Return a response dict for platform's webhook verification handshake,
        or None if this body isn't a challenge."""
        raise NotImplementedError

    async def parse_event(self, body: dict) -> NormalizedEvent | None:
        raise NotImplementedError

    async def send_text(self, target: ReplyTarget, text: str) -> None:
        raise NotImplementedError
