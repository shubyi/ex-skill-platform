"""Heuristic salience scoring for memory chunks.

Pure-Python, regex-based — runs on every chunk in milliseconds, so we can
score the entire corpus without any LLM cost. The score is a 0–100 integer
meant to surface "high-signal" memories: emotional moments, opinions,
named specifics, and conflicts/resolutions get bumped; trivial reactions
("嗯", "哦", "好的") get penalized.

Used by the build pipeline (chunk creation + rescore) and by downstream
samplers (entity extraction, persona generation) that want to prioritise
the chunks most worth spending LLM tokens on.
"""
from __future__ import annotations

import re

# Word lists are deliberately short — they're triggers, not exhaustive lexica.
# False positives are fine; the score is a coarse ranking signal, not a label.
_EMOTION_KW = (
    "开心", "高兴", "快乐", "幸福", "甜", "爱你", "想你", "想念", "心动",
    "难过", "伤心", "委屈", "哭", "眼泪", "失落", "心痛", "心疼", "孤单",
    "生气", "气死", "讨厌", "烦", "怒", "无语",
    "害怕", "怕", "紧张", "焦虑", "担心",
    "惊喜", "惊讶", "意外", "震惊",
    "羡慕", "嫉妒", "崩溃",
)
_OPINION_KW = (
    "我觉得", "我认为", "我想", "我希望", "我喜欢", "我讨厌",
    "我不喜欢", "我宁愿", "我应该", "我以为", "其实",
    "其实我", "我真的", "对我来说",
)
_CONFLICT_KW = (
    "吵", "对不起", "道歉", "原谅", "和好", "分手", "冷战", "误会",
    "生气", "你错了", "我错了",
)
_INTENT_KW = (
    "约", "见面", "一起", "明天", "今晚", "周末", "出去",
    "结婚", "买", "决定", "答应",
)
_QUESTION_RE = re.compile(r"[？?]")
_DATE_RE = re.compile(
    r"\d{4}[-/年]?\d{1,2}[-/月]?\d{1,2}"  # 2024-05-12 / 2024年5月12 / 20240512
    r"|\d{1,2}月\d{1,2}[日号]?"           # 5月12 / 5月12日
    r"|\d{1,2}:\d{2}|\d{1,2}点\d{0,2}"   # 14:30 / 14点 / 14点30
    r"|今天|明天|昨天|后天|前天|大前天|大后天|周[一二三四五六日天]|星期[一二三四五六日天]|周末"
)
_BIG_NUMBER_RE = re.compile(r"\d{3,}")  # 3+ digit numbers — money, ages, distances
_NAME_LIKE_RE = re.compile(
    r"@[\w]+|[A-Z][a-z]{2,}|[一-鿿]{1,3}(?=老师|哥|姐|妹|弟|爸|妈|总|姨|叔)"
)

# Trivial single-word reactions — exclude before scoring substantive content.
_LOW_VALUE_RE = re.compile(
    r"^(嗯+|哦+|啊+|哈+|呵+|对+|是+|好+|行+|可以|没事|ok|OK)[。！？!?\.\s]*$"
)


def score_chunk(text: str) -> int:
    """Return a 0–100 salience score for a chunk of dialog/memory text."""
    if not text:
        return 0
    body = text.strip()
    if not body:
        return 0

    if _LOW_VALUE_RE.match(body):
        return 5  # trivial reactions still rank above empty, but well below the floor

    score = 30  # baseline so substantive content starts above the trivial floor

    # Length bonus — saturating around 1500 chars
    score += int(15 * min(1.0, min(len(body), 3000) / 1500))

    # Multi-turn density: more newlines = more dialog turns packed in
    turn_count = body.count("\n")
    score += min(8, turn_count // 2)

    if any(kw in body for kw in _EMOTION_KW):
        score += 15
    if any(kw in body for kw in _OPINION_KW):
        score += 10
    if any(kw in body for kw in _CONFLICT_KW):
        score += 8
    if any(kw in body for kw in _INTENT_KW):
        score += 6
    if _QUESTION_RE.search(body):
        score += 4
    if _DATE_RE.search(body):
        score += 4
    if _BIG_NUMBER_RE.search(body):
        score += 3
    if _NAME_LIKE_RE.search(body):
        score += 5

    return max(0, min(100, score))
