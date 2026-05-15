"""Lightweight SVG-based CAPTCHA + brute-force throttle.

Stores the (captcha_id -> answer) pair and the per-IP / per-email failure
counters in Redis. We deliberately avoid Pillow / external assets so the
backend image does not need a rebuild.
"""
from __future__ import annotations

import random
import secrets
from urllib.parse import quote

from app.db.redis import get_redis

CAPTCHA_TTL = 300  # seconds — captcha valid for 5 min
CAPTCHA_LEN = 4
# avoid 0/O/1/I/L confusion
_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"

FAIL_TTL = 600  # 10 min sliding window for "frequent attempts"
FAIL_THRESHOLD = 3  # >= 3 fails inside the window forces captcha


def _gen_text() -> str:
    return "".join(random.choice(_ALPHABET) for _ in range(CAPTCHA_LEN))


def _render_svg(text: str) -> str:
    width, height = 140, 48
    palette = ["#ec4899", "#f97316", "#a855f7", "#0ea5e9", "#16a34a", "#dc2626"]
    chars: list[str] = []
    for i, ch in enumerate(text):
        x = 14 + i * 28 + random.randint(-3, 3)
        y = 32 + random.randint(-4, 4)
        rotate = random.randint(-25, 25)
        color = random.choice(palette)
        chars.append(
            f'<text x="{x}" y="{y}" fill="{color}" font-size="28" '
            f'font-family="Georgia,serif" font-weight="bold" '
            f'transform="rotate({rotate} {x} {y})">{ch}</text>'
        )
    lines: list[str] = []
    for _ in range(4):
        x1, y1 = random.randint(0, width), random.randint(0, height)
        x2, y2 = random.randint(0, width), random.randint(0, height)
        color = random.choice(["#fbcfe8", "#fed7aa", "#e9d5ff", "#bae6fd"])
        lines.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'stroke="{color}" stroke-width="1.5"/>'
        )
    dots: list[str] = []
    for _ in range(36):
        cx, cy = random.randint(0, width), random.randint(0, height)
        dots.append(f'<circle cx="{cx}" cy="{cy}" r="1" fill="#fda4af" opacity="0.55"/>')
    body = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="100%" height="100%" fill="#fff7ed" rx="8"/>'
        + "".join(lines)
        + "".join(dots)
        + "".join(chars)
        + "</svg>"
    )
    return body


class CaptchaService:
    def __init__(self) -> None:
        self.redis = get_redis()

    # ----------------------- captcha lifecycle -----------------------

    async def issue(self) -> dict:
        cid = secrets.token_urlsafe(12)
        text = _gen_text()
        await self.redis.setex(f"captcha:{cid}", CAPTCHA_TTL, text)
        svg = _render_svg(text)
        # data URI so the frontend can drop it straight into <img src=...>
        data_uri = "data:image/svg+xml;utf8," + quote(svg, safe="")
        return {"captcha_id": cid, "image": data_uri, "expires_in": CAPTCHA_TTL}

    async def verify(self, captcha_id: str | None, answer: str | None) -> bool:
        if not captcha_id or not answer:
            return False
        key = f"captcha:{captcha_id}"
        stored = await self.redis.get(key)
        if not stored:
            return False
        # one-shot: drop the puzzle so it can't be replayed
        await self.redis.delete(key)
        return stored.strip().upper() == answer.strip().upper()

    # ----------------------- abuse throttle -----------------------

    async def record_failure(self, key_id: str) -> int:
        k = f"auth:fail:{key_id}"
        n = await self.redis.incr(k)
        if n == 1:
            await self.redis.expire(k, FAIL_TTL)
        return int(n)

    async def reset_failures(self, key_id: str) -> None:
        await self.redis.delete(f"auth:fail:{key_id}")

    async def fail_count(self, key_id: str) -> int:
        v = await self.redis.get(f"auth:fail:{key_id}")
        try:
            return int(v) if v is not None else 0
        except (TypeError, ValueError):
            return 0

    async def require_captcha(self, *key_ids: str) -> bool:
        for kid in key_ids:
            if await self.fail_count(kid) >= FAIL_THRESHOLD:
                return True
        return False
