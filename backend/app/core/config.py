from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "shiyi"
    app_env: str = "development"
    api_prefix: str = "/api"
    cors_origins: str = "http://localhost:3000"

    database_url: str = "postgresql+asyncpg://shiyi:shiyi@localhost:5432/shiyi"
    redis_url: str = "redis://localhost:6379/0"

    arango_url: str = "http://localhost:8529"
    arango_user: str = "root"
    arango_password: str = "shiyi"
    arango_db: str = "shiyi"
    arango_graph_name: str = "character_graph"
    arango_vector_collection: str = "memory_vectors"
    arango_vector_dimension: int = 1024

    mineru_api_base: str = "https://mineru.net"
    mineru_api_token: str = ""
    mineru_default_mode: str = "precise"
    mineru_default_model_version: str = "vlm"
    mineru_poll_interval_seconds: int = 3
    mineru_poll_timeout_seconds: int = 600

    siliconflow_api_base: str = "https://api.siliconflow.cn/v1"
    siliconflow_api_key: str = ""
    siliconflow_chat_model: str = "deepseek-ai/DeepSeek-V4-Flash"
    siliconflow_extractor_model: str = "Pro/zai-org/GLM-4.7"
    siliconflow_embedding_model: str = "Qwen/Qwen3-Embedding-8B"
    siliconflow_embedding_dimensions: int = 1024
    siliconflow_rerank_model: str = "BAAI/bge-reranker-v2-m3"
    siliconflow_rerank_top_n: int = 10
    siliconflow_timeout_seconds: int = 120
    siliconflow_max_retries: int = 3

    # Xiaomi MiMo — multimodal (chat + vision + audio + TTS)
    mimo_api_base: str = "https://token-plan-cn.xiaomimimo.com/v1"
    mimo_api_key: str = ""
    mimo_user_agent: str = "claude-cli/2.1.123"
    mimo_chat_model: str = "mimo-v2.5-pro"
    mimo_vision_model: str = "mimo-v2.5-pro"
    mimo_tts_model: str = "mimo-v2.5-tts-voiceclone"
    mimo_tts_default_voice: str = "default"

    # Optional providers (set keys to enable in admin)
    openai_api_base: str = "https://api.openai.com/v1"
    openai_api_key: str = ""
    anthropic_api_base: str = "https://api.anthropic.com/v1"
    anthropic_api_key: str = ""

    # ── Per-task provider/model selection (overridable via runtime settings)
    chat_provider: str = "mimo"           # default; falls back to siliconflow if unconfigured
    chat_model: str = "mimo-v2.5-pro"
    vision_provider: str = "mimo"
    vision_model: str = "mimo-v2.5-pro"
    tts_provider: str = "mimo"
    tts_model: str = "mimo-v2.5-tts-voiceclone"
    embedding_provider: str = "siliconflow"
    embedding_model: str = "Qwen/Qwen3-Embedding-8B"
    rerank_provider: str = "siliconflow"
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    # Structured-task LLM (entity / event / preference / relationship /
    # promotion / profile extraction). Default routes to SiliconFlow's
    # GLM-4.7 — cheap and good at JSON. Switch to mimo / openai / etc via
    # runtime_settings if extraction quality matters more than cost.
    extractor_provider: str = "siliconflow"
    extractor_model: str = ""  # empty → fall back to siliconflow_extractor_model
    # Per-task provider override for tasks whose evidence trips mimo's
    # safety filter on emotional couple-chat content ("想死"/"分手"/"心碎"
    # etc). Profile / entity / relationship extraction all hit this when
    # the chat corpus is the source. Pin them to siliconflow (GLM-4.7)
    # where the same content passes cleanly. Empty string → fall back to
    # extractor_provider. Hot-path tasks (event summary, preference,
    # promotion) stay on the global extractor_provider so mimo keeps being
    # the free default where it actually works.
    profile_provider: str = "siliconflow"
    profile_model: str = ""
    entity_provider: str = "siliconflow"
    entity_model: str = ""
    relationship_provider: str = "siliconflow"
    relationship_model: str = ""

    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7

    upload_dir: str = "/app/uploads"
    chat_upload_dir: str = "/app/private_uploads/chat"
    chat_url_ttl_seconds: int = 6 * 3600
    default_signup_credits: int = 200
    chat_credits_per_message: int = 1
    embedding_credits_per_chunk: int = 1
    profile_credits_per_build: int = 5

    # Chat context budget (in characters). Trigger rolling summary when older
    # messages exceed this; keep last `chat_recent_messages` verbatim.
    chat_recent_messages: int = 6
    chat_summary_trigger_chars: int = 6000
    chat_summary_target_chars: int = 1500
    # RAG controls
    rag_vector_recall: int = 30
    rag_rerank_top_n: int = 6
    rag_chunk_char_limit: int = 400
    rag_total_char_limit: int = 5000
    rag_min_rerank_score: float = 0.1
    rag_skip_rerank_below: int = 3
    # Memory promotion thresholds (online conversation hook).
    # Tuned defaults: HOLD_FLOOR=50 lets moderately-confident candidates land
    # in memory_candidates so they can accumulate via recurrence_count and
    # eventually clear PROMOTE_FLOOR; trivial chitchat below 50 still drops.
    promotion_hold_floor: int = 50
    promotion_promote_floor: int = 80
    promotion_turn_interval: int = 6
    promotion_recency_messages: int = 12
    promotion_merge_threshold: float = 0.9
    # Promotion-bridge: link conversation candidates to build-tier candidates
    # via cosine similarity. Empirically a short LLM-distilled candidate
    # ("我喜欢吃辣"/"回家好累需要安抚") sits at cos≈0.55-0.65 from a build
    # cluster centroid (mean of 8 long chat chunks) even when they really
    # do refer to the same memory — the length/style asymmetry suppresses
    # cosine. Default 0.55 captures real semantic neighbours; the
    # `bridge_promote_after=2` recurrence gate filters single-shot noise.
    promotion_bridge_threshold: float = 0.55
    promotion_bridge_promote_after: int = 2
    # Forgetting / archive sweep — applied by MemoryForgetService.archive_stale.
    # Default half-life of 60 days means an unused memory loses half its
    # effective strength every 2 months; archive_floor=20 means rows whose
    # effective strength drops below 20 (out of 100) get archived.
    forgetting_half_life_days: int = 60
    forgetting_archive_floor: int = 20
    # Per-stage concurrency for the build pipeline (event clustering,
    # entity/preference/relationship extraction batches). 5 keeps SiliconFlow
    # / mimo well under typical QPS limits while delivering ~5x speedup.
    extract_concurrency: int = 5
    # Event extraction filtering — without these a 9k-chunk chat character
    # produces 1200+ low-signal event candidates and burns hours of LLM time.
    # Tier dispatch on the 5-dim importance score:
    #   final >= event_min_importance_score → MemoryEvent (LLM summary + LTM)
    #   final >= event_candidate_floor      → MemoryCandidate (no LLM, holds
    #                                          for recurrence-based promotion)
    #   final <  event_candidate_floor      → dropped
    # Defaults match the empirical 5-dim distribution: ~96 clusters ≥80
    # become events, ~288 clusters 60-79 become candidates, the long tail
    # of 40-59 / 20-39 / 0-19 drops.
    event_max_count: int = 200
    event_min_importance_score: int = 80
    event_candidate_floor: int = 60
    # Phase 2 — LLM judge: after writing events, run a second-opinion pass
    # on the highest-scored ones with a structured-JSON prompt to mimo.
    # Outputs a per-event {memory_type, importance, reason, should_store};
    # events the LLM rejects get marked status='archived'. Off by default
    # (costs N more LLM calls per build); flip on once base scoring is
    # tuned and you want the LLM-aligned filter.
    event_llm_judge_enabled: bool = False
    event_llm_judge_top_n: int = 50
    event_llm_judge_batch_size: int = 5

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
