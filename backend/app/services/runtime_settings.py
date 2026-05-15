"""Runtime-overridable settings.

We keep the env-baseline `Settings` (loaded once at process start) but allow
admins to override a curated subset of fields via the `system_settings` table.
The whitelist below is the *only* set of keys that may be changed at runtime —
sensitive values like API keys, JWT secret, DB URL stay env-only.

Service code should call `await load_overrides(db)` and then
`base_settings.model_copy(update=overrides)` to get an effective Settings
instance for the current request.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings


class SettingSpec:
    __slots__ = ("key", "type", "label", "description", "category", "min", "max")

    def __init__(
        self,
        key: str,
        type_: str,
        label: str,
        description: str,
        category: str,
        min_: float | None = None,
        max_: float | None = None,
    ):
        self.key = key
        self.type = type_  # "int" | "float" | "str"
        self.label = label
        self.description = description
        self.category = category
        self.min = min_
        self.max = max_


# Curated whitelist. Any key not in here cannot be set via the admin UI.
EDITABLE_SETTINGS: list[SettingSpec] = [
    # --- Chat & summary ---
    SettingSpec("chat_recent_messages", "int", "最近原文条数",
                "保留多少条最近消息原文进入 prompt", "chat", 1, 30),
    SettingSpec("chat_summary_trigger_chars", "int", "触发摘要字符数",
                "除最近原文外的旧对话累计超过这个字符数就触发摘要", "chat", 500, 80000),
    SettingSpec("chat_summary_target_chars", "int", "摘要目标字符数",
                "希望模型输出的摘要长度，硬上限是这个的 3 倍", "chat", 200, 8000),
    # --- RAG ---
    SettingSpec("rag_vector_recall", "int", "向量召回数",
                "ArangoDB 一次召回多少条候选", "rag", 5, 200),
    SettingSpec("rag_rerank_top_n", "int", "Rerank 保留数",
                "rerank 后保留多少条进入 prompt 和证据面板", "rag", 1, 30),
    SettingSpec("rag_chunk_char_limit", "int", "单条字符上限",
                "每条记忆 chunk 在 prompt 中最多保留多少字符", "rag", 100, 2000),
    SettingSpec("rag_total_char_limit", "int", "总字符上限",
                "全部 RAG 记忆在 prompt 里的字符总上限", "rag", 1000, 30000),
    SettingSpec("rag_min_rerank_score", "float", "Rerank 最低分",
                "低于此分数的 chunk 被丢弃", "rag", 0.0, 1.0),
    SettingSpec("rag_skip_rerank_below", "int", "跳过 rerank 阈值",
                "召回数小于此值时跳过 rerank（省一次 API 调用）", "rag", 0, 20),
    # --- Memory promotion (online conversation hook) ---
    SettingSpec("promotion_hold_floor", "int", "Promotion HOLD 阈值",
                "候选记忆得分 >= 此阈值才进 candidate pool（< 此值直接丢）", "promotion", 0, 100),
    SettingSpec("promotion_promote_floor", "int", "Promotion 直升阈值",
                "候选记忆得分 >= 此阈值直接写入长期记忆", "promotion", 0, 100),
    SettingSpec("promotion_turn_interval", "int", "Promotion 触发间隔（轮）",
                "对话每 N 条消息触发一次 promotion 抽取", "promotion", 2, 50),
    SettingSpec("promotion_recency_messages", "int", "Promotion 扫描窗口",
                "promotion 每次取最近多少条消息进 LLM 抽取", "promotion", 4, 50),
    SettingSpec("promotion_merge_threshold", "float", "向量合并阈值",
                "新记忆与已有 LTM 余弦相似度 >= 此值时合并而非新建", "promotion", 0.5, 1.0),
    SettingSpec("promotion_bridge_threshold", "float", "桥接相似度阈值",
                "对话候选 vs build-tier 候选 centroid 余弦 >= 此值视为同一记忆，bump recurrence_count", "promotion", 0.5, 1.0),
    SettingSpec("promotion_bridge_promote_after", "int", "桥接升级阈值",
                "build 候选累计 recurrence_count 达到此值即升级到 LTM", "promotion", 1, 10),
    # --- Forgetting / archive sweep ---
    SettingSpec("forgetting_half_life_days", "int", "记忆半衰期（天）",
                "未被召回的 LTM 行每 N 天有效强度减半。配合 archive_floor 决定多久归档",
                "forgetting", 7, 365),
    SettingSpec("forgetting_archive_floor", "int", "归档下限",
                "effective_strength < 此值的 LTM 行被 archive_stale 任务归档",
                "forgetting", 0, 100),
    # --- Build pipeline concurrency ---
    SettingSpec("extract_concurrency", "int", "抽取并发度",
                "事件聚类 / 实体 / 偏好 / 关系抽取每阶段最多并发多少个 LLM 调用",
                "build", 1, 30),
    SettingSpec("event_max_count", "int", "事件最多数",
                "build_events 取按重要度排序后的前 N 个簇做 LLM 摘要",
                "build", 20, 2000),
    SettingSpec("event_min_importance_score", "int", "事件最低分",
                "重要度 >= 此值才走 LLM 摘要落入 MemoryEvent",
                "build", 0, 100),
    SettingSpec("event_candidate_floor", "int", "候选记忆下限",
                "重要度 >= 此值且 < 事件最低分时写入 MemoryCandidate（不调 LLM），低于此值丢弃",
                "build", 0, 100),
    SettingSpec("event_llm_judge_enabled", "bool", "LLM 二审开关",
                "build_events 完成后用 mimo 对 top N 事件跑结构化二审，rejected 的标记 archived",
                "build"),
    SettingSpec("event_llm_judge_top_n", "int", "LLM 二审数量",
                "二审最多评估多少个 events（按 salience_score 排序取 top）",
                "build", 5, 500),
    SettingSpec("event_llm_judge_batch_size", "int", "LLM 二审批量",
                "每次 LLM 调用同时评估多少个 event，越大越省 token 但 prompt 增长",
                "build", 1, 20),
    # --- Per-task provider routing ---
    SettingSpec("chat_provider", "str", "聊天 Provider",
                "可选：siliconflow / mimo / openai / anthropic_compat", "providers"),
    SettingSpec("chat_model", "str", "聊天 Model",
                "对应 provider 上的模型 ID（如 mimo-v2.5-pro / Qwen/Qwen3-Chat 等）", "providers"),
    SettingSpec("vision_provider", "str", "视觉 Provider",
                "若与 chat_provider 不同，遇到图片时切到这个", "providers"),
    SettingSpec("vision_model", "str", "视觉 Model", "对应视觉模型 ID", "providers"),
    SettingSpec("tts_provider", "str", "TTS Provider", "默认 mimo", "providers"),
    SettingSpec("tts_model", "str", "TTS Model",
                "默认 mimo-v2.5-tts-voiceclone（支持音色克隆）", "providers"),
    SettingSpec("embedding_provider", "str", "Embedding Provider",
                "默认 siliconflow", "providers"),
    SettingSpec("embedding_model", "str", "Embedding Model",
                "默认 Qwen/Qwen3-Embedding-8B", "providers"),
    SettingSpec("rerank_provider", "str", "Rerank Provider",
                "默认 siliconflow", "providers"),
    SettingSpec("rerank_model", "str", "Rerank Model",
                "默认 BAAI/bge-reranker-v2-m3", "providers"),
    SettingSpec("extractor_provider", "str", "抽取 Provider",
                "实体/事件/偏好/关系/promotion 用的 LLM Provider，默认 siliconflow（GLM-4.7）",
                "providers"),
    SettingSpec("extractor_model", "str", "抽取 Model",
                "对应 provider 上的模型 ID。留空时回落到 siliconflow_extractor_model",
                "providers"),
    SettingSpec("profile_provider", "str", "Profile Provider",
                "角色画像/关系记忆生成专用 provider。情感对话内容容易触发 mimo 安全审核，默认 siliconflow",
                "providers"),
    SettingSpec("profile_model", "str", "Profile Model",
                "对应 profile_provider 上的模型 ID。留空时回落到 siliconflow_extractor_model",
                "providers"),
    SettingSpec("entity_provider", "str", "Entity Provider",
                "实体抽取专用 provider。涉及对话敏感词时 mimo 会拒绝，默认 siliconflow",
                "providers"),
    SettingSpec("entity_model", "str", "Entity Model",
                "对应 entity_provider 上的模型 ID。留空时回落到 siliconflow_extractor_model",
                "providers"),
    SettingSpec("relationship_provider", "str", "Relationship Provider",
                "关系抽取专用 provider，默认 siliconflow",
                "providers"),
    SettingSpec("relationship_model", "str", "Relationship Model",
                "对应 relationship_provider 上的模型 ID。留空时回落到 siliconflow_extractor_model",
                "providers"),
    # --- Billing ---
    SettingSpec("default_signup_credits", "int", "新用户初始额度",
                "管理员创建用户时给的初始 credits", "billing", 0, 100000),
    SettingSpec("chat_credits_per_message", "int", "每条对话扣费",
                "每次发消息扣多少 credits", "billing", 0, 100),
    SettingSpec("embedding_credits_per_chunk", "int", "每个 chunk embedding 扣费",
                "为每条记忆生成向量时扣多少 credits", "billing", 0, 100),
    SettingSpec("profile_credits_per_build", "int", "每次构建 profile 扣费",
                "生成人设/记忆/图谱一次扣多少 credits", "billing", 0, 1000),
]

EDITABLE_KEYS = {s.key for s in EDITABLE_SETTINGS}


def _coerce(spec: SettingSpec, raw: Any) -> Any:
    if spec.type == "int":
        v = int(raw)
        if spec.min is not None and v < spec.min:
            raise ValueError(f"{spec.key} must be >= {spec.min}")
        if spec.max is not None and v > spec.max:
            raise ValueError(f"{spec.key} must be <= {spec.max}")
        return v
    if spec.type == "float":
        v = float(raw)
        if spec.min is not None and v < spec.min:
            raise ValueError(f"{spec.key} must be >= {spec.min}")
        if spec.max is not None and v > spec.max:
            raise ValueError(f"{spec.key} must be <= {spec.max}")
        return v
    return str(raw)


async def load_overrides(db: AsyncSession) -> dict[str, Any]:
    """Read overrides from system_settings, coerce to declared types."""
    result = await db.execute(text("SELECT key, value FROM system_settings"))
    rows = result.fetchall()
    spec_by_key = {s.key: s for s in EDITABLE_SETTINGS}
    out: dict[str, Any] = {}
    for key, raw in rows:
        spec = spec_by_key.get(key)
        if not spec:
            continue
        try:
            value = raw if not isinstance(raw, str) else json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        try:
            out[key] = _coerce(spec, value)
        except (TypeError, ValueError):
            continue
    return out


async def effective_settings(db: AsyncSession) -> Settings:
    """env-baseline Settings + DB overrides applied (does not mutate cache)."""
    base = get_settings()
    overrides = await load_overrides(db)
    if not overrides:
        return base
    return base.model_copy(update=overrides)


async def write_overrides(
    db: AsyncSession,
    updates: dict[str, Any],
    *,
    updated_by: str | None = None,
) -> dict[str, Any]:
    """Validate and upsert keys; raises ValueError for any invalid key/value.
    Returns the coerced map of what was written."""
    spec_by_key = {s.key: s for s in EDITABLE_SETTINGS}
    coerced: dict[str, Any] = {}
    for k, v in updates.items():
        spec = spec_by_key.get(k)
        if not spec:
            raise ValueError(f"unknown or non-editable setting: {k}")
        coerced[k] = _coerce(spec, v)

    for key, value in coerced.items():
        await db.execute(
            text(
                """
                INSERT INTO system_settings (key, value, updated_by, updated_at)
                VALUES (:key, CAST(:value AS JSONB), CAST(:updated_by AS UUID), NOW())
                ON CONFLICT (key) DO UPDATE SET
                    value = EXCLUDED.value,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                """
            ),
            {"key": key, "value": json.dumps(value), "updated_by": updated_by},
        )
    await db.commit()
    return coerced


async def reset_override(db: AsyncSession, key: str) -> None:
    if key not in EDITABLE_KEYS:
        raise ValueError(f"unknown setting: {key}")
    await db.execute(text("DELETE FROM system_settings WHERE key = :k"), {"k": key})
    await db.commit()
