"""Extract UserPreference rows from MemoryChunk content.

Two flavours, distinguished by `subject`:
- subject="user"      → inferred preferences of the human user from their
                        own messages ("我喜欢/讨厌/想要 X").
- subject="character" → inferred preferences of the AI character from their
                        utterances inside the source material (e.g. when the
                        material is dialogue between two real people, the
                        non-user side becomes the character).

The pipeline only fires on chunks containing opinion-marker keywords so we
don't burn tokens on dialogue that has no preference signal at all.
"""
from __future__ import annotations

import asyncio
import json
import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Entity, MemoryChunk, UserPreference
from app.services.arango_graph_service import ArangoGraphService
from app.services.extractor_llm import extractor_chat
from app.services.runtime_settings import effective_settings
from app.services.siliconflow_client import SiliconFlowClient

OPINION_MARKERS = (
    "喜欢", "讨厌", "爱", "恨", "想要", "想吃", "想去", "受不了",
    "我宁愿", "宁可", "拒绝", "不喜欢", "最爱",
)


class PreferenceExtractionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
        self.siliconflow = SiliconFlowClient()
        self.graph = ArangoGraphService()
        self._overrides_loaded = False

    async def _ensure_overrides(self) -> None:
        if self._overrides_loaded:
            return
        try:
            self.settings = await effective_settings(self.db)
        except Exception:
            pass
        self._overrides_loaded = True

    async def extract(
        self,
        character_id: str,
        max_chunks: int = 400,
        batch_char_budget: int = 10000,
        per_chunk_chars: int = 1200,
    ) -> dict:
        await self._ensure_overrides()
        result = await self.db.execute(
            select(MemoryChunk)
            .where(MemoryChunk.character_id == UUID(character_id))
            .order_by(MemoryChunk.salience_score.desc().nullslast(), MemoryChunk.created_at.asc())
            .limit(max_chunks)
        )
        chunks = [c for c in result.scalars().all() if any(kw in (c.content or "") for kw in OPINION_MARKERS)]
        if not chunks:
            return {"chunks": 0, "preferences": 0, "embedded": 0, "errors": 0}

        # Cache entity name → id once so we can resolve target_entity_id cheaply.
        entity_index = await self._entity_index(character_id)

        batches: list[list] = []
        cur: list = []
        cur_chars = 0
        for ch in chunks:
            text = (ch.content or "")[:per_chunk_chars]
            if cur and cur_chars + len(text) > batch_char_budget:
                batches.append(cur)
                cur = []
                cur_chars = 0
            cur.append(ch)
            cur_chars += len(text)
        if cur:
            batches.append(cur)

        upserted = 0
        errors = 0
        new_prefs: list[UserPreference] = []

        # Concurrent batch LLM calls bounded by extract_concurrency. We
        # collect raw preference lists then sequentially upsert (DB writes
        # need to stay on a single session).
        concurrency = max(1, int(getattr(self.settings, "extract_concurrency", 5)))
        sem = asyncio.Semaphore(concurrency)

        async def _extract_one(batch):
            text_block = "\n".join(
                f"[{i}] {(ch.content or '')[:per_chunk_chars]}" for i, ch in enumerate(batch)
            )[:batch_char_budget]
            prompt = f"""
你是用户偏好抽取器。从下面的素材中找到表达"喜好/厌恶/偏向/避免"的句子，提炼成 JSON。
字段：
{{"preferences":[{{"subject":"user|character","polarity":"like|dislike|prefer|avoid","target":"偏好对象（具体物品/活动/话题）","strength":0-100,"evidence_chunk_indices":[0]}}]}}

规则：
- subject 默认 "user"；如果素材里说话方明显不是用户本人（例如"她说她喜欢..."），用 "character"。
- target 要短、具体、可以作为名词短语用。
- 没找到任何偏好就返回 {{"preferences": []}}。

素材：
{text_block}

只输出 JSON。
""".strip()
            async with sem:
                try:
                    response = await extractor_chat(
                        self.settings,
                        self.siliconflow,
                        messages=[
                            {"role": "system", "content": "你只能输出严格 JSON。"},
                            {"role": "user", "content": prompt},
                        ],
                        temperature=0.0,
                        top_p=0.5,
                        stream=False,
                        enable_thinking=False,
                    )
                    data = _safe_json(response["choices"][0]["message"]["content"])
                    if not isinstance(data, dict):
                        return []
                    return data.get("preferences", []) or []
                except Exception:
                    return None

        batch_results = await asyncio.gather(*[_extract_one(b) for b in batches])

        for batch, raw_prefs in zip(batches, batch_results):
            if raw_prefs is None:
                errors += 1
                continue
            for raw in raw_prefs:
                pref = await self._upsert_preference(character_id, batch, raw, entity_index)
                if pref is not None:
                    new_prefs.append(pref)
                    upserted += 1

        if new_prefs:
            await self.db.commit()
        embed_stats = await self._embed_preferences(character_id, new_prefs)

        return {
            "chunks": len(chunks),
            "preferences": upserted,
            "embedded": embed_stats.get("embedded", 0),
            "merged": embed_stats.get("merged", 0),
            "errors": errors,
        }

    async def _entity_index(self, character_id: str) -> dict[str, UUID]:
        result = await self.db.execute(
            select(Entity).where(Entity.character_id == UUID(character_id))
        )
        index: dict[str, UUID] = {}
        for entity in result.scalars().all():
            index[entity.canonical_name.lower()] = entity.id
            for alias in entity.aliases or []:
                if isinstance(alias, str):
                    index.setdefault(alias.lower(), entity.id)
        return index

    async def _upsert_preference(
        self,
        character_id: str,
        batch: list[MemoryChunk],
        raw: dict,
        entity_index: dict[str, UUID],
    ) -> UserPreference | None:
        if not isinstance(raw, dict):
            return None
        subject = (raw.get("subject") or "user").strip().lower()
        if subject not in {"user", "character"}:
            subject = "user"
        polarity = (raw.get("polarity") or "like").strip().lower()
        if polarity not in {"like", "dislike", "prefer", "avoid"}:
            polarity = "like"
        target = (raw.get("target") or "").strip()
        if not target:
            return None
        strength = int(raw.get("strength") or 50)
        chunk_ids: list[str] = []
        for local_idx in raw.get("evidence_chunk_indices") or []:
            if isinstance(local_idx, int) and 0 <= local_idx < len(batch):
                chunk_ids.append(str(batch[local_idx].id))

        target_entity_id = entity_index.get(target.lower())

        # Idempotency: same (character_id, subject, polarity, target) → merge.
        existing = await self.db.execute(
            select(UserPreference).where(
                UserPreference.character_id == UUID(character_id),
                UserPreference.subject == subject,
                UserPreference.polarity == polarity,
                UserPreference.target == target,
            )
        )
        pref = existing.scalar_one_or_none()
        if pref:
            pref.strength = max(pref.strength or 0, strength)
            merged = list({*(pref.evidence_chunk_ids or []), *chunk_ids})
            if merged != (pref.evidence_chunk_ids or []):
                pref.evidence_chunk_ids = merged
            return pref

        pref = UserPreference(
            character_id=UUID(character_id),
            subject=subject,
            polarity=polarity,
            target=target[:255],
            target_entity_id=target_entity_id,
            strength=strength,
            evidence_chunk_ids=chunk_ids,
            embedding_status="pending",
            status="active",
        )
        self.db.add(pref)
        await self.db.flush()
        return pref

    async def _embed_preferences(
        self, character_id: str, prefs: list[UserPreference]
    ) -> dict:
        pending = [p for p in prefs if p.embedding_status == "pending"]
        if not pending:
            return {"embedded": 0, "merged": 0}
        texts = [f"{p.subject} {p.polarity} {p.target}" for p in pending]
        try:
            response = await self.siliconflow.create_embeddings(texts)
            vectors = [item["embedding"] for item in response["data"]]
        except Exception:
            return {"embedded": 0, "merged": 0}

        embedded = 0
        merged = 0
        for pref, vector in zip(pending, vectors):
            try:
                # Same merge gate as events. Two preferences mean the same
                # thing if their (subject, polarity, target) embed to within
                # 0.9 cosine — typical for paraphrases like "辣的" / "辣食物".
                similar = self.graph.find_similar(
                    "preferences_vectors", str(character_id), vector,
                    threshold=float(getattr(self.settings, "promotion_merge_threshold", 0.9)),
                    exclude_key=str(pref.id),
                )
                if similar:
                    other_id = similar.get("preference_id") or similar.get("_key")
                    if other_id:
                        try:
                            other_row = await self.db.get(UserPreference, UUID(str(other_id)))
                        except (ValueError, AttributeError):
                            other_row = None
                        if other_row and other_row.id != pref.id and other_row.subject == pref.subject:
                            other_row.evidence_chunk_ids = list({
                                *(other_row.evidence_chunk_ids or []),
                                *(pref.evidence_chunk_ids or []),
                            })
                            other_row.strength = max(
                                other_row.strength or 0, pref.strength or 0
                            )
                            existing_meta = other_row.meta or {}
                            other_row.meta = {
                                **existing_meta,
                                "merged_count": (existing_meta.get("merged_count") or 0) + 1,
                            }
                            pref.status = "merged"
                            pref.embedding_status = "merged"
                            pref.meta = {
                                **(pref.meta or {}),
                                "merged_into": str(other_row.id),
                                "merge_similarity": float(similar.get("similarity") or 0),
                            }
                            merged += 1
                            continue

                key = str(pref.id)
                self.graph.upsert_preference_vector(
                    {
                        "_key": key,
                        "preference_id": str(pref.id),
                        "character_id": str(pref.character_id),
                        "subject": pref.subject,
                        "polarity": pref.polarity,
                        "target": pref.target,
                        "strength": pref.strength,
                        "embedding": vector,
                        "status": "active",
                    }
                )
                pref.arango_vector_key = key
                pref.embedding_status = "embedded"
                embedded += 1
            except Exception:
                pref.embedding_status = "retryable_failed"
        if embedded or merged:
            await self.db.commit()
        return {"embedded": embedded, "merged": merged}


_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")


def _safe_json(content: str):
    if not content:
        return None
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = _JSON_BLOCK_RE.search(text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
