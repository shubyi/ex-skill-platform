"""Time-decay-based forgetting for long-term memory.

Goal: stop LTM from growing forever. Memories that haven't been recalled
in a long time get their effective strength decayed; once it falls below
a configurable floor, the periodic archive job marks them status='archived'
so they stop showing up in retrieval (they stay in the DB for audit /
manual restore).

The decay shape is exponential — `decay = 0.5 ** (days_since / half_life)`.
With the default `half_life_days = 60`:

  days untouched | decay factor
  ─────────────────────────────
       0         |   1.00
      30         |   0.71
      60         |   0.50
     120         |   0.25
     240         |   0.06

`effective_strength` = `raw_strength * decay`, rounded.

Archive contract: a row is archived when `effective_strength < archive_floor`
(default 20). Strength-aware on purpose — a high-strength preference like
"我妈住在上海" (strength=90) survives longer untouched than a low-strength
casual mention (strength=40), which matches how human memory actually
works.

This module is intentionally pure — no DB, no LLM. Callers project the
result onto their tables. See MemoryForgetService for the I/O wrapper.
"""
from __future__ import annotations

from datetime import datetime, timezone
from math import pow

DEFAULT_HALF_LIFE_DAYS = 60
DEFAULT_ARCHIVE_FLOOR = 20  # rows with effective_strength below this get archived


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def days_since(last_seen_at: datetime | None, now: datetime | None = None) -> float:
    """Return non-negative days elapsed since last_seen_at. If last_seen_at
    is None (legacy row predating the column), treat as just-now so we
    don't immediately archive everything on first deployment."""
    if last_seen_at is None:
        return 0.0
    now = now or _utcnow()
    if last_seen_at.tzinfo is None:
        # Treat naive timestamps as UTC.
        last_seen_at = last_seen_at.replace(tzinfo=timezone.utc)
    delta = now - last_seen_at
    return max(0.0, delta.total_seconds() / 86400.0)


def decay_factor(
    last_seen_at: datetime | None,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    now: datetime | None = None,
) -> float:
    """Exponential decay factor in [0, 1]. half_life_days is when factor=0.5."""
    if half_life_days <= 0:
        return 1.0
    days = days_since(last_seen_at, now=now)
    return pow(0.5, days / half_life_days)


def effective_strength(
    raw_strength: int | None,
    last_seen_at: datetime | None,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    now: datetime | None = None,
) -> int:
    """Apply decay to a strength score. Result clamped to [0, 100]."""
    if raw_strength is None:
        return 0
    factor = decay_factor(last_seen_at, half_life_days=half_life_days, now=now)
    out = int(round(raw_strength * factor))
    return max(0, min(100, out))


def should_archive(
    raw_strength: int | None,
    last_seen_at: datetime | None,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    archive_floor: int = DEFAULT_ARCHIVE_FLOOR,
    now: datetime | None = None,
) -> bool:
    """True when the row's effective strength has decayed below the floor."""
    return effective_strength(
        raw_strength, last_seen_at, half_life_days=half_life_days, now=now
    ) < archive_floor
