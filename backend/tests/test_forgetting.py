"""Decay / archive contract tests for the forgetting mechanism.

The decay function is pure — no DB / Arango — so all of these run offline
and serve as the spec for what 'half-life' and 'archive_floor' mean."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.forgetting import (
    DEFAULT_ARCHIVE_FLOOR,
    DEFAULT_HALF_LIFE_DAYS,
    days_since,
    decay_factor,
    effective_strength,
    should_archive,
)


def _t(days_ago: float) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days_ago)


def test_decay_at_zero_days_is_full_strength():
    assert decay_factor(_t(0), half_life_days=60) == pytest.approx(1.0, abs=0.01)


def test_decay_at_half_life_is_one_half():
    assert decay_factor(_t(60), half_life_days=60) == pytest.approx(0.5, abs=0.01)


def test_decay_at_two_half_lives_is_one_quarter():
    assert decay_factor(_t(120), half_life_days=60) == pytest.approx(0.25, abs=0.01)


def test_decay_with_null_last_seen_treated_as_fresh():
    """Legacy rows that predate the column shouldn't be insta-archived."""
    assert decay_factor(None) == 1.0
    assert effective_strength(80, None) == 80


def test_effective_strength_clamped_to_0_100():
    # Negative days from a future timestamp shouldn't blow past 100.
    future = datetime.now(timezone.utc) + timedelta(days=10)
    assert 0 <= effective_strength(80, future) <= 100


def test_effective_strength_with_none_input_is_zero():
    assert effective_strength(None, _t(0)) == 0


def test_should_archive_strong_recent_memory_keeps():
    assert should_archive(90, _t(10), half_life_days=60, archive_floor=20) is False


def test_should_archive_weak_old_memory_archives():
    # strength=40, ~120 days old → effective ≈ 10, below floor 20.
    assert should_archive(40, _t(120), half_life_days=60, archive_floor=20) is True


def test_should_archive_strong_but_very_old_archives():
    # strength=90, 365 days old → effective ≈ 90 * 0.5^(365/60) ≈ 1.3, archived.
    assert should_archive(90, _t(365), half_life_days=60, archive_floor=20) is True


def test_should_archive_strength_protects_high_signal_memories():
    """Same age, different strengths — strong memory survives, weak doesn't."""
    weak = should_archive(30, _t(90), half_life_days=60, archive_floor=20)
    strong = should_archive(90, _t(90), half_life_days=60, archive_floor=20)
    assert weak is True
    assert strong is False


def test_days_since_returns_zero_for_future_timestamps():
    """Defensive: clock skew shouldn't make decay negative."""
    future = datetime.now(timezone.utc) + timedelta(hours=2)
    assert days_since(future) == 0.0


def test_decay_with_naive_timestamp_treated_as_utc():
    """Some legacy rows have naive datetimes (no tzinfo). Don't crash."""
    naive = datetime.utcnow() - timedelta(days=30)
    assert 0 < decay_factor(naive, half_life_days=60) <= 1


def test_defaults_are_documented():
    assert DEFAULT_HALF_LIFE_DAYS == 60
    assert DEFAULT_ARCHIVE_FLOOR == 20
