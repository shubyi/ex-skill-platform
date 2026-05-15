"""Pure-function tests for the promotion-pipeline scoring formula.

We don't need a DB connection — `MemoryPromotionService._score` is static
in spirit (it only uses the candidate dict + transcript), so we test it
directly on synthetic candidates."""
from __future__ import annotations

from app.services.memory_promotion_service import (
    HOLD_FLOOR,
    PROMOTE_FLOOR,
    MemoryPromotionService,
)


def _score(cand, transcript=""):
    return MemoryPromotionService._score(cand, transcript)


def test_emotional_event_scores_high():
    cand = {
        "type": "event",
        "title": "求婚",
        "content": "在山顶他求婚了，我哭了，特别幸福开心。",
        "emotion": "幸福",
    }
    # An emotional event that *recurs* in the conversation transcript should
    # at least clear the hold floor — single-mention emotional events are
    # expected to drop on the floor by design (caller can re-promote on
    # later recurrence).
    transcript = "我哭了 我开心 求婚那一天太美了 后来回想求婚还是会感动"
    score, breakdown = _score(cand, transcript=transcript)
    assert score >= HOLD_FLOOR
    assert breakdown["emotional_intensity"] >= breakdown["future_usefulness"]


def test_single_mention_emotional_event_holds_but_does_not_auto_promote():
    """With the tuned HOLD_FLOOR=50 / PROMOTE_FLOOR=80 contract, a vivid but
    single-mentioned emotional event sits in the candidate pool: it's strong
    enough to track (clears HOLD_FLOOR) but doesn't auto-promote until it
    recurs (hasn't cleared PROMOTE_FLOOR yet)."""
    from app.services.memory_promotion_service import PROMOTE_FLOOR

    cand = {
        "type": "event",
        "title": "求婚",
        "content": "在山顶他求婚了，我哭了，特别幸福开心。",
        "emotion": "幸福",
    }
    score, _ = _score(cand, transcript="我哭了 我开心")
    assert HOLD_FLOOR <= score < PROMOTE_FLOOR


def test_trivial_chitchat_scores_low():
    cand = {
        "type": "event",
        "title": "嗯",
        "content": "嗯",
        "emotion": "",
    }
    score, _ = _score(cand)
    assert score < HOLD_FLOOR


def test_fact_outranks_equal_event():
    fact = {"type": "fact", "title": "住在上海", "content": "我住在上海徐汇区", "emotion": ""}
    event = {"type": "event", "title": "去过上海", "content": "我去过上海", "emotion": ""}
    fact_score, _ = _score(fact)
    event_score, _ = _score(event)
    # Fact has the highest future_usefulness weight; even with similar
    # importance/recurrence, it should score >= event.
    assert fact_score >= event_score


def test_recurrence_lifts_score():
    cand = {"type": "preference", "title": "辣的", "content": "我喜欢辣的", "emotion": ""}
    once_score, _ = _score(cand, transcript="我喜欢辣的")
    many_score, _ = _score(cand, transcript=" ".join(["辣的"] * 10))
    assert many_score > once_score


def test_promote_floor_above_hold_floor():
    # Sanity — design contract.
    assert PROMOTE_FLOOR > HOLD_FLOOR


def test_score_clamped_to_0_100():
    # Synthetic ridiculous content that maxes out every signal.
    body = "开心 难过 心动 求婚 结婚 心痛 哭 笑 生气 委屈 紧张 焦虑 害怕"
    cand = {"type": "fact", "title": body, "content": body * 10, "emotion": "幸福"}
    score, _ = _score(cand, transcript=body * 50)
    assert 0 <= score <= 100
