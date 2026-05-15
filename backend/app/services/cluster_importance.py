"""Score chat / doc clusters by likely "importance" using a 5-dimensional
weighted model with per-type weights, vectorised uniqueness/recurrence
from chunk embeddings, and a final percentile normalisation that spreads
scores cleanly across the 0-100 range.

Key idea:
  raw_score = Σ weights[type][dim] × dim_score(cluster)
  final     = 0.7 × raw + 0.3 × percentile(raw)

Five dimensions (each 0-100):
  emotional_weight     — how emotionally charged
  relationship_weight  — how much it shifts the relationship
  future_usefulness    — how likely it will matter in future chats
  uniqueness           — how different from the rest of the corpus
  recurrence           — how often this topic re-appears

Then per-type weight tables (event / preference / fact / relationship /
emotion / conversation) so a "fact about user's address" doesn't have to
score high on emotional intensity to land in LTM.

All math is numpy-vectorised; pairwise cosine on the centroid matrix is
~200ms for 1200 clusters.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Sequence

import numpy as np


# ─────────────────────── KEYWORD DICTIONARIES ───────────────────────────

# Broad emotion vocabulary — used for ratio + count signals.
EMOTION_KW = (
    # 喜悦 / 爱
    "开心", "高兴", "快乐", "幸福", "欣喜", "兴奋", "激动", "欢喜",
    "甜", "美", "爽", "舒服", "满足", "暖", "温暖", "贴心",
    "笑", "笑死", "哈哈", "笑哭",
    "爱你", "我爱你", "想你", "想念", "思念", "心动", "动心", "心跳", "脸红",
    "宠", "疼", "在乎",
    # 悲伤
    "难过", "伤心", "委屈", "心痛", "心疼", "心碎", "痛苦", "难受",
    "哭", "眼泪", "流泪", "泪", "啜泣", "抽噎",
    "失落", "落寞", "孤单", "孤独", "寂寞", "空虚",
    "失望", "无助", "无奈",
    # 愤怒
    "生气", "气死", "愤怒", "恼火", "火大", "暴怒",
    "讨厌", "烦", "烦死", "怒", "无语", "气愤",
    # 恐惧 / 焦虑
    "害怕", "怕", "恐惧", "畏惧", "恐慌",
    "紧张", "焦虑", "不安", "担心", "忧虑", "焦灼",
    "压力", "压抑",
    # 惊讶
    "惊喜", "惊讶", "意外", "震惊", "不敢相信", "卧槽",
    # 复杂
    "羡慕", "嫉妒", "吃醋", "酸",
    "尴尬", "无地自容", "羞愧", "自卑",
    "后悔", "遗憾", "可惜", "悔",
    "感动", "感激", "感谢", "感恩",
)

# High-intensity events that almost always justify long-term memory.
# Big bonus when present — these are life-event flags.
HIGH_INTENSITY_KW = (
    "崩溃", "绝望", "心碎", "痛哭", "嚎啕大哭", "失声痛哭",
    "求婚", "嫁给我", "娶你", "结婚", "订婚", "领证", "婚礼", "蜜月", "离婚",
    "分手", "分开", "断绝",
    "出轨", "劈腿", "背叛", "欺骗",
    "去世", "死了", "离世", "走了",
    "想不开", "活不下去", "不想活", "自杀",
    "怀孕", "有了", "生孩子", "流产",
    "生病", "住院", "手术", "癌",
    "失业", "破产",
)

# Preference markers — first-person "I want / I like / I hate" patterns.
PREFERENCE_KW = (
    # 喜好
    "我喜欢", "我爱", "我超喜欢", "我特别喜欢", "我超爱", "我最爱",
    "我倾向", "我偏向", "我宁愿", "我宁可", "我比较喜欢",
    "我想要", "我想吃", "我想去", "我想买", "我想看", "我想玩", "我想听",
    "我希望", "我期待", "我盼望", "我向往",
    # 厌恶
    "我讨厌", "我恨", "我不喜欢", "我厌恶", "我反感",
    "我受不了", "我忍不了", "我吃不消", "我看不下去",
    "我拒绝", "我不想", "我不要", "不喜",
    "讨厌死了", "烦死了", "气死了",
    # 偏好句式
    "对我来说", "在我看来", "我觉得", "我认为", "我以为",
    "我个人", "依我看", "其实我",
)

# First-person factual self-disclosure — name / location / family / job.
FACT_KW = (
    # 身份
    "我是", "我叫", "我名字", "我姓", "我的名字",
    "我今年", "我岁了", "我的生日", "我生日",
    # 居住 / 来源
    "我住", "我家", "我家在", "我老家", "我户籍", "我从", "我来自",
    # 工作 / 学习
    "我工作", "我职业", "我上班", "我公司", "我同事", "我老板",
    "我学校", "我专业", "我大学", "我读", "我毕业", "我导师",
    # 家庭 / 关系
    "我妈", "我爸", "我父", "我母", "我弟", "我妹", "我哥", "我姐",
    "我儿子", "我女儿", "我老婆", "我老公", "我对象", "我女朋友", "我男朋友",
    "我前任", "我前女友", "我前男友",
    # 健康 / 财务
    "我体重", "我身高", "我血型",
)

# Relationship-changing events. High-signal — any one of these in a
# cluster usually warrants a memory event.
RELATIONSHIP_KW = (
    # 起始
    "第一次见面", "第一次见", "初次相识", "刚认识", "认识你", "我们认识",
    "在一起", "牵手", "牵了手", "确定关系", "成为情侣", "正式交往",
    "告白", "表白", "做我女朋友", "做我男朋友", "做我老婆", "做我老公",
    # 升级 / 重大节点
    "求婚", "嫁给我", "娶你", "结婚", "订婚", "领证", "婚礼", "蜜月",
    "怀孕", "生孩子", "宝宝",
    # 承诺
    "我爱你", "永远", "一辈子", "陪你", "陪我", "守护你", "保护你", "等你",
    "答应", "承诺", "保证", "发誓", "起誓",
    "信任", "依赖", "靠你",
    # 危机
    "分手", "分开", "断绝", "结束",
    "争吵", "吵架", "冷战", "冷暴力", "不理", "无视",
    "出轨", "劈腿", "背叛", "欺骗",
    "误会", "误解",
    "原谅", "和好", "复合",
    # 重大生活事件
    "去世", "离世", "走了",
    "生病", "住院", "手术",
    "搬家", "出国", "异地", "回国",
    "失业", "辞职", "找到工作",
    # 称呼变化
    "宝贝", "亲爱的", "媳妇", "改口",
    # 纪念日
    "情人节", "纪念日", "周年", "我们的日子",
)

# Intent / commitment / forward-looking keywords.
INTENT_KW = (
    "约", "约定", "预约", "见面", "聚",
    "明天", "今晚", "今天", "周末", "出去", "出门",
    "下周", "下个月", "明年", "等会",
    "决定", "答应", "承诺", "保证", "发誓",
    "买", "购买", "下单", "订",
    "结婚", "求婚", "去看", "去玩",
)

# Concrete date / time markers. Strong "future_usefulness" signal.
DATE_RE = re.compile(
    r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}|"
    r"\d{1,2}月\d{1,2}[日号]?|"
    r"\d{1,2}:\d{2}|\d{1,2}点\d{0,2}|"
    r"今天|明天|昨天|后天|前天|大前天|大后天|"
    r"周[一二三四五六日天]|星期[一二三四五六日天]|"
    r"周末|早上|中午|下午|晚上|凌晨|"
    r"上午|傍晚|半夜"
)


# ────────────────────── PER-TYPE WEIGHT TABLES ──────────────────────────

CLUSTER_TYPES = ("event", "preference", "fact", "relationship", "emotion", "conversation")

TYPE_WEIGHTS: dict[str, dict[str, float]] = {
    # Sums to 1.0 per row.
    "event":         {"emotional": 0.25, "relationship": 0.25, "future": 0.20, "uniqueness": 0.15, "recurrence": 0.15},
    "preference":    {"emotional": 0.10, "relationship": 0.05, "future": 0.40, "uniqueness": 0.15, "recurrence": 0.30},
    "fact":          {"emotional": 0.05, "relationship": 0.05, "future": 0.50, "uniqueness": 0.30, "recurrence": 0.10},
    "relationship":  {"emotional": 0.20, "relationship": 0.40, "future": 0.20, "uniqueness": 0.10, "recurrence": 0.10},
    "emotion":       {"emotional": 0.50, "relationship": 0.10, "future": 0.15, "uniqueness": 0.10, "recurrence": 0.15},
    "conversation":  {"emotional": 0.20, "relationship": 0.20, "future": 0.25, "uniqueness": 0.15, "recurrence": 0.20},
}


# ────────────────────────── PER-DIMENSION SCORERS ──────────────────────


def _cluster_body(cluster) -> str:
    return "\n".join((c.content or "") for c in cluster) if cluster else ""


def emotional_weight(cluster) -> float:
    """0-100. Counts emotion keywords + bonus for high-intensity life events."""
    if not cluster:
        return 0.0
    body = _cluster_body(cluster)
    emotion_hits = sum(body.count(kw) for kw in EMOTION_KW)
    high_hits = sum(body.count(kw) for kw in HIGH_INTENSITY_KW)
    # Per-chunk emotion ratio — a few chunks with intense emotion beats lots
    # of chunks with one emotion word each.
    emotion_chunks = sum(
        1 for c in cluster if any(kw in (c.content or "") for kw in EMOTION_KW)
    )
    ratio = emotion_chunks / len(cluster)
    base = min(40.0, emotion_hits * 4.0)
    return float(min(100.0, base + ratio * 35.0 + high_hits * 25.0))


def relationship_weight(cluster) -> float:
    """0-100. Hits on relationship-change vocabulary, weighted high because
    these are the rarest + most consequential events in a chat corpus."""
    if not cluster:
        return 0.0
    body = _cluster_body(cluster)
    rel_hits = sum(1 for kw in RELATIONSHIP_KW if kw in body)
    high_hits = sum(1 for kw in HIGH_INTENSITY_KW if kw in body)
    return float(min(100.0, rel_hits * 18.0 + high_hits * 30.0))


def future_usefulness(cluster) -> float:
    """0-100. How likely this content is reused in future chats — preferences,
    facts, dates, intents, named entities."""
    if not cluster:
        return 0.0
    body = _cluster_body(cluster)
    pref_hit = any(kw in body for kw in PREFERENCE_KW)
    fact_hit = any(kw in body for kw in FACT_KW)
    intent_hit = any(kw in body for kw in INTENT_KW)
    has_date = bool(DATE_RE.search(body))
    entity_count = len({eid for c in cluster for eid in (c.entity_ids or [])})
    avg_chars = sum(len(c.content or "") for c in cluster) / len(cluster)
    score = (
        (35.0 if pref_hit else 0.0)
        + (35.0 if fact_hit else 0.0)
        + (15.0 if intent_hit else 0.0)
        + (10.0 if has_date else 0.0)
        + min(20.0, entity_count * 4.0)
        + min(15.0, avg_chars / 30.0)
    )
    return float(min(100.0, score))


# Uniqueness + recurrence: vectorised over the full cluster centroid matrix.
# Caller passes pairwise cosine similarity (M×M, diagonal zeroed) so we can
# slice per cluster without redoing the matrix multiply.

def _uniqueness_from_pairwise(pairwise_row: np.ndarray) -> float:
    """0-100. Average cosine to the 5 most-similar OTHER clusters; subtract
    from 1 to make "outliers" score high."""
    if pairwise_row.size == 0:
        return 50.0
    k = min(5, pairwise_row.size)
    if k == 0:
        return 50.0
    top_k = np.partition(pairwise_row, -k)[-k:]
    avg_sim = float(top_k.mean())
    # In practice avg_sim sits in [0.5, 0.95] for chat corpora. Map (1-sim)
    # × 333 so 0.05 distance → 17, 0.30 distance → 99.
    return float(min(100.0, max(0.0, (1.0 - avg_sim) * 333.0)))


def _recurrence_from_pairwise(pairwise_row: np.ndarray, threshold: float = 0.85) -> float:
    """0-100 via lookup: how many other clusters are highly similar."""
    if pairwise_row.size == 0:
        return 0.0
    similar_count = int((pairwise_row >= threshold).sum())
    if similar_count >= 4:
        return 100.0
    if similar_count == 3:
        return 75.0
    if similar_count == 2:
        return 50.0
    if similar_count == 1:
        return 20.0
    return 0.0


# ────────────────────────────── TYPE CLASSIFIER ─────────────────────────


def classify_cluster_type(cluster) -> str:
    """Cheap rule-based classifier — first match wins. Order matters:
    relationship > preference > fact > emotion > event > conversation."""
    if not cluster:
        return "conversation"
    body = _cluster_body(cluster)

    # Relationship-changing events take priority — they're the rarest and
    # most consequential.
    if any(kw in body for kw in RELATIONSHIP_KW):
        return "relationship"
    # Strong first-person preference statements.
    if any(kw in body for kw in PREFERENCE_KW):
        return "preference"
    # Self-disclosed factual claims about the user/character.
    if any(kw in body for kw in FACT_KW):
        return "fact"
    # High emotion density (count + ratio).
    emotion_hits = sum(body.count(kw) for kw in EMOTION_KW)
    emotion_chunks = sum(
        1 for c in cluster if any(kw in (c.content or "") for kw in EMOTION_KW)
    )
    ratio = emotion_chunks / len(cluster)
    if emotion_hits >= 3 and ratio > 0.3:
        return "emotion"
    # Long, substantive content — likely an event description.
    avg_chars = sum(len(c.content or "") for c in cluster) / len(cluster)
    if avg_chars > 100:
        return "event"
    return "conversation"


# ─────────────────────────── COMPOSITE SCORER ───────────────────────────


def score_cluster(
    cluster,
    pairwise_row: np.ndarray,
    weights: dict[str, dict[str, float]] | None = None,
) -> tuple[str, float, dict[str, float]]:
    """Return (cluster_type, raw_score_0_100, breakdown).

    pairwise_row: this cluster's row of the M×M cosine matrix (diagonal
    already zeroed). Used for uniqueness + recurrence — pass np.zeros(0)
    if no embeddings are available; both dimensions return neutral.
    """
    weights = weights or TYPE_WEIGHTS
    cluster_type = classify_cluster_type(cluster)
    e = emotional_weight(cluster)
    r = relationship_weight(cluster)
    f = future_usefulness(cluster)
    u = _uniqueness_from_pairwise(pairwise_row)
    rc = _recurrence_from_pairwise(pairwise_row)
    w = weights.get(cluster_type, weights["conversation"])
    raw = (
        w["emotional"] * e
        + w["relationship"] * r
        + w["future"] * f
        + w["uniqueness"] * u
        + w["recurrence"] * rc
    )
    return cluster_type, float(min(100.0, max(0.0, raw))), {
        "emotional": int(round(e)),
        "relationship": int(round(r)),
        "future": int(round(f)),
        "uniqueness": int(round(u)),
        "recurrence": int(round(rc)),
    }


# ──────────────────── PERCENTILE NORMALISATION ──────────────────────────


def percentile_normalize(raw_scores: list[float]) -> list[float]:
    """Map raw scores to percentile rank × 100. Highest raw score → 100,
    lowest → ~0. Stable for ties (uses argsort-of-argsort)."""
    if not raw_scores:
        return []
    arr = np.asarray(raw_scores, dtype=np.float32)
    # rank 0 = highest; (1 - rank/(n-1)) * 100 makes top 100, bottom 0.
    n = len(arr)
    if n == 1:
        return [100.0]
    order = np.argsort(-arr, kind="stable")
    ranks = np.empty(n, dtype=np.int64)
    ranks[order] = np.arange(n)
    pct = (1.0 - ranks / (n - 1)) * 100.0
    return [float(x) for x in pct]


def blend_with_percentile(raw: float, pct: float, raw_weight: float = 0.7) -> int:
    """final = raw_weight × raw + (1 - raw_weight) × percentile, clamped."""
    final = raw_weight * raw + (1.0 - raw_weight) * pct
    return int(round(min(100.0, max(0.0, final))))


