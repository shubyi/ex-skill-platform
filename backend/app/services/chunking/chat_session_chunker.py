"""Re-parse normalized chat text back into structured messages, then
group into conversational sessions.

The chat-import pipeline (chat_import_service) already parses WeChat /
QQ / ChatLab exports into structured messages and renders them as
`{speaker} {timestamp}\\n{content}\\n` blocks separated by blank lines.
At chunking time we re-parse those blocks (cheap regex, no LLM) and
group consecutive messages into sessions.

Session boundary rules (any one triggers a split):
1. time gap between adjacent messages > CHAT_SESSION_TIME_GAP_MIN
2. accumulated session size ≥ CHAT_SESSION_MAX_CHARS
3. accumulated turn count ≥ CHAT_SESSION_MAX_TURNS

Each session becomes 1 Chunk whose meta records:
  - source_kind = "chat_session"
  - speakers = unique speakers in this session
  - time_range = [first_iso, last_iso] (None when timestamps unparseable)
  - turn_count
  - chunk_strategy = "chat_session"

Tolerates both HH:MM (legacy WeChat exports) and ISO 8601 (ChatLab /
modern exports) timestamps. When timestamps are missing or unparseable,
falls back to size+turn-count limits only — chunks still come out
coherent, just without the time-gap-based splits.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.services.chunking.base import (
    CHAT_SESSION_MAX_CHARS,
    CHAT_SESSION_MAX_TURNS,
    CHAT_SESSION_TIME_GAP_MIN,
    Chunk,
)


# Header line: "{speaker} {timestamp}". Speaker is anything up to the last
# whitespace before a recognised timestamp — non-greedy so multi-word names
# work, but emoji (🍇 etc., outside the BMP) and supplementary-plane chars
# are also accepted (the previous fixed char class rejected them).
# Timestamp can be HH:MM[:SS] or ISO 8601, optionally trailing 'Z' / offset.
_HEADER_RE = re.compile(
    r"^(?P<speaker>.+?)\s+"
    r"(?P<ts>"
    r"\d{4}-\d{1,2}-\d{1,2}[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+\-]\d{2}:?\d{2})?"
    r"|\d{1,2}:\d{2}(?::\d{2})?"
    r")\s*$"
)


@dataclass
class _ParsedMessage:
    speaker: str
    raw_ts: str
    parsed_ts: datetime | None
    content: str


def _parse_timestamp(ts: str) -> datetime | None:
    """Try ISO 8601 first; fall back to None for HH:MM-only timestamps
    (we have no anchoring date so they're unsafe to absolutize)."""
    if not ts:
        return None
    # ISO 8601 — handle the 'Z' suffix (Python's fromisoformat is OK with
    # offsets but didn't accept 'Z' until 3.11; we're on 3.12 so it's fine).
    if "T" in ts or "-" in ts[:8]:
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _parse_messages(text: str) -> list[_ParsedMessage]:
    lines = (text or "").splitlines()
    messages: list[_ParsedMessage] = []
    current: _ParsedMessage | None = None
    for line in lines:
        m = _HEADER_RE.match(line.rstrip())
        if m:
            if current and current.content.strip():
                messages.append(current)
            current = _ParsedMessage(
                speaker=m.group("speaker").strip(),
                raw_ts=m.group("ts"),
                parsed_ts=_parse_timestamp(m.group("ts")),
                content="",
            )
            continue
        if current is None:
            continue
        # Skip blank separator lines between messages.
        if not line.strip() and not current.content:
            continue
        current.content = f"{current.content}\n{line}".strip() if current.content else line.strip()
    if current and current.content.strip():
        messages.append(current)
    return messages


def _render_session(messages: list[_ParsedMessage]) -> str:
    parts: list[str] = []
    for m in messages:
        header = f"{m.speaker} {m.raw_ts}".strip()
        parts.append(header)
        parts.append(m.content)
        parts.append("")
    return "\n".join(parts).strip()


def _session_meta(messages: list[_ParsedMessage]) -> dict:
    speakers = sorted({m.speaker for m in messages if m.speaker})
    timestamps = [m.parsed_ts for m in messages if m.parsed_ts]
    time_range = None
    if timestamps:
        time_range = [
            min(timestamps).isoformat(),
            max(timestamps).isoformat(),
        ]
    return {
        "source_kind": "chat_session",
        "chunk_strategy": "chat_session",
        "speakers": speakers,
        "time_range": time_range,
        "turn_count": len(messages),
    }


def split_chat_text(
    text: str,
    *,
    max_chars: int = CHAT_SESSION_MAX_CHARS,
    max_turns: int = CHAT_SESSION_MAX_TURNS,
    time_gap_min: float = CHAT_SESSION_TIME_GAP_MIN,
) -> list[Chunk]:
    """Group structured messages into session-shaped chunks. If the input
    doesn't parse as messages at all, returns a single raw Chunk so the
    caller can fall back without a separate code path."""
    messages = _parse_messages(text)
    if not messages:
        return [
            Chunk(
                content=(text or "").strip(),
                meta={"source_kind": "raw", "chunk_strategy": "chat_session_fallback"},
            )
        ] if (text or "").strip() else []

    gap = timedelta(minutes=time_gap_min)
    sessions: list[list[_ParsedMessage]] = []
    current: list[_ParsedMessage] = []
    current_chars = 0
    for msg in messages:
        if current:
            last = current[-1]
            too_long = current_chars + len(msg.content) > max_chars
            too_many_turns = len(current) >= max_turns
            time_gap_too_big = (
                last.parsed_ts is not None
                and msg.parsed_ts is not None
                and (msg.parsed_ts - last.parsed_ts) > gap
            )
            if too_long or too_many_turns or time_gap_too_big:
                sessions.append(current)
                current = []
                current_chars = 0
        current.append(msg)
        current_chars += len(msg.content)
    if current:
        sessions.append(current)

    chunks: list[Chunk] = []
    for session in sessions:
        rendered = _render_session(session)
        if not rendered:
            continue
        chunks.append(Chunk(content=rendered, meta=_session_meta(session)))
    return chunks
