"""Pull persons / places / events / phrases / emotions out of MemoryChunk
content via batched LLM calls. Persists to the Entity table and (when an
embedding is produced) to the entities_vectors Arango collection so the
multi-source retriever can surface entities by semantic similarity at chat
time.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Entity, MemoryChunk
from app.services.arango_graph_service import (
    ArangoGraphService,
    vertex_collection_for_entity,
)
from app.services.extractor_llm import extractor_chat
from app.services.runtime_settings import effective_settings
from app.services.siliconflow_client import SiliconFlowClient


class EntityExtractionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
        self.siliconflow = SiliconFlowClient()
        self.graph = ArangoGraphService()
        self._overrides_loaded = False

    async def _ensure_overrides(self) -> None:
        """Merge runtime_settings overrides (extractor_provider, etc.) onto
        self.settings. Without this, get_settings() in __init__ returns the
        env-baseline only and admin-set overrides silently don't apply."""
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
        max_chunks: int = 600,
        batch_char_budget: int = 12000,
        per_chunk_chars: int = 1500,
    ) -> dict:
        await self._ensure_overrides()
        # Pick the top-N most salient chunks, then sort them chronologically so
        # the LLM sees a coherent timeline instead of a scrambled best-of reel.
        result = await self.db.execute(
            select(MemoryChunk)
            .where(MemoryChunk.character_id == UUID(character_id))
            .order_by(MemoryChunk.salience_score.desc().nullslast(), MemoryChunk.created_at.asc())
            .limit(max_chunks)
        )
        top_chunks = list(result.scalars().all())
        if not top_chunks:
            return {"chunks_total": 0, "chunks_sampled": 0, "batches": 0, "entities": 0, "errors": 0}
        chunks = sorted(top_chunks, key=lambda c: c.created_at or 0)

        # Pack chunks into batches that fit the LLM's per-call text budget.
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
        chunk_to_entities: dict[str, set[str]] = {}
        touched_entities: dict[str, Entity] = {}

        # Concurrent batch LLM calls bounded by extract_concurrency. Each
        # call is read-only (LLM extraction); we collect raw_entities lists
        # then sequentially upsert into the DB after all calls return.
        concurrency = max(1, int(getattr(self.settings, "extract_concurrency", 5)))
        sem = asyncio.Semaphore(concurrency)

        async def _extract_one(batch):
            text_block = "\n".join(
                f"[{i}] {(ch.content or '')[:per_chunk_chars]}" for i, ch in enumerate(batch)
            )[:batch_char_budget]
            prompt = f"""
从以下素材中抽取实体，按 JSON 输出。字段：
{{"entities":[{{"entity_type":"person|place|event|phrase|emotion","canonical_name":"...","aliases":["..."],"summary":"一句话描述这个实体在素材里的形象/作用","confidence":0-100,"chunk_indices":[0,1]}}]}}

抽取规则（很重要）：
- 只抽取**实在的**实体：人物、地点、有名字的活动/事件、有意义的短语口头禅、情绪种类。
- 不要把 ISO 时间戳（如 2025-09-14T12:11:40.000Z）、消息时间、文件路径、URL、UUID、消息编号当作实体。
- event 类型只用于**有名字的具体事件**（如"求婚"/"分手"/"武汉之行"），而不是"消息发送"/"视频通话"这种泛化动作。
- canonical_name 应该是 1-15 个字的中文短词，不要长句子或 JSON 结构。
- 没有可靠实体就返回 {{"entities": []}}。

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
                        provider=(getattr(self.settings, "entity_provider", "") or None),
                        model_override=(getattr(self.settings, "entity_model", "") or None),
                        temperature=0.0,
                        top_p=0.5,
                        max_tokens=2048,
                        stream=False,
                        enable_thinking=False,
                    )
                    content = response["choices"][0]["message"]["content"]
                    data = self._extract_json(content)
                    return data.get("entities", [])
                except Exception:
                    return None

        batch_results = await asyncio.gather(*[_extract_one(b) for b in batches])

        for batch, raw_entities in zip(batches, batch_results):
            if raw_entities is None:
                errors += 1
                continue
            for raw in raw_entities:
                entity_type = (raw.get("entity_type") or "").strip()
                name = (raw.get("canonical_name") or "").strip()
                if not entity_type or not name:
                    continue
                # Post-filter LLM noise — ISO timestamps, URLs, raw IDs, and
                # over-long fragments leak through despite the prompt warning.
                # These crowd the graph with hundreds of meaningless event
                # entities ("2025-09-14T12:11:40.000Z") that drown signal in
                # graph-overview / expand_related queries.
                if _is_noise_entity(entity_type, name):
                    continue
                existing_q = await self.db.execute(
                    select(Entity).where(
                        Entity.character_id == UUID(character_id),
                        Entity.entity_type == entity_type,
                        Entity.canonical_name == name,
                    )
                )
                entity = existing_q.scalar_one_or_none()
                aliases = [a for a in (raw.get("aliases") or []) if isinstance(a, str)]
                confidence = int(raw.get("confidence") or 60)
                summary = (raw.get("summary") or "").strip() or None
                if entity:
                    entity.aliases = list({*(entity.aliases or []), *aliases})
                    entity.confidence = max(entity.confidence or 0, confidence)
                    if summary and not entity.summary:
                        entity.summary = summary
                    entity.last_seen_at = datetime.now(timezone.utc)
                    if entity.embedding_status == "embedded" and summary and summary != entity.summary:
                        # Summary changed → mark for re-embedding next pass.
                        entity.embedding_status = "pending"
                else:
                    entity = Entity(
                        character_id=UUID(character_id),
                        entity_type=entity_type,
                        canonical_name=name,
                        aliases=aliases,
                        confidence=confidence,
                        summary=summary,
                        embedding_status="pending",
                        last_seen_at=datetime.now(timezone.utc),
                    )
                    self.db.add(entity)
                    await self.db.flush()
                touched_entities[str(entity.id)] = entity
                upserted += 1
                for local_idx in raw.get("chunk_indices") or []:
                    if isinstance(local_idx, int) and 0 <= local_idx < len(batch):
                        chunk_to_entities.setdefault(str(batch[local_idx].id), set()).add(str(entity.id))

        if chunk_to_entities:
            chunk_by_id = {str(c.id): c for c in chunks}
            for cid, ids in chunk_to_entities.items():
                ch = chunk_by_id.get(cid)
                if ch is not None:
                    ch.entity_ids = list({*(ch.entity_ids or []), *ids})
        await self.db.commit()

        # Also sweep up any character-scoped entity that's still pending an
        # embedding — this catches legacy rows from before the embedding
        # column existed, and rows the LLM happened not to touch this batch.
        # Without this, entities that were extracted long ago never become
        # vector-searchable.
        pending_result = await self.db.execute(
            select(Entity).where(
                Entity.character_id == UUID(character_id),
                Entity.embedding_status.in_(["pending", "retryable_failed"]),
            )
        )
        to_embed: dict[str, Entity] = {str(e.id): e for e in touched_entities.values()}
        for entity in pending_result.scalars().all():
            to_embed.setdefault(str(entity.id), entity)

        embedded = await self._embed_entities(character_id, list(to_embed.values()))

        # Reverse-link entity refs back into chunks. The LLM-extraction loop
        # only writes entity_ids onto sampled chunks (~6% of corpus); without
        # this pass, the other 94% stay unlabeled and downstream relationship
        # extraction (which gates on chunks ≥ 2 entity_ids) starves.
        backfill = await self.backfill_entity_refs(character_id)

        # Merge same-type entities whose embeddings are near-duplicates
        # ("想念"/"想你了"/"思念" all become one canonical emotion node).
        # Runs *after* backfill so chunk references migrate cleanly.
        try:
            dedupe = await self.dedupe_by_embedding(character_id, threshold=0.82)
        except Exception:
            dedupe = {"merged": 0, "deleted": 0}

        return {
            "chunks_total": len(top_chunks),
            "chunks_sampled": len(chunks),
            "batches": len(batches),
            "entities": upserted,
            "embedded": embedded,
            "errors": errors,
            "backfill_chunks_updated": backfill.get("chunks_updated", 0),
            "deduped": dedupe.get("deleted", 0),
        }

    async def _embed_entities(self, character_id: str, entities: list[Entity]) -> int:
        """Embed any entity whose embedding is pending and that has a name or
        summary worth embedding. Best-effort: a graph/network failure leaves
        embedding_status=pending so a later run picks it up."""
        pending = [e for e in entities if e.embedding_status == "pending"]
        if not pending:
            return 0
        texts = [
            f"{e.canonical_name}: {e.summary}" if e.summary else e.canonical_name
            for e in pending
        ]
        try:
            response = await self.siliconflow.create_embeddings(texts)
            vectors = [item["embedding"] for item in response["data"]]
        except Exception:
            return 0

        embedded = 0
        for entity, vector in zip(pending, vectors):
            try:
                key = str(entity.id)
                self.graph.upsert_entity_vector(
                    {
                        "_key": key,
                        "entity_id": str(entity.id),
                        "character_id": str(entity.character_id),
                        "canonical_name": entity.canonical_name,
                        "entity_type": entity.entity_type,
                        "aliases": entity.aliases,
                        "summary": entity.summary,
                        "embedding": vector,
                        "embedding_model": self.settings.siliconflow_embedding_model,
                        "embedding_dim": self.settings.siliconflow_embedding_dimensions,
                        "status": "active",
                    }
                )
                # Also upsert into the type-specific vertex collection so
                # graph_overview / expand_related can include topic/project/
                # object nodes — not just persons.
                try:
                    typed_collection = vertex_collection_for_entity(entity.entity_type)
                    self.graph.upsert_vertex(
                        typed_collection,
                        {
                            "_key": key,
                            "character_id": str(entity.character_id),
                            "entity_id": str(entity.id),
                            "entity_type": entity.entity_type,
                            "canonical_name": entity.canonical_name,
                            "aliases": entity.aliases or [],
                            "summary": entity.summary,
                        },
                    )
                except Exception:
                    # Non-fatal — vector still landed; graph overview just
                    # won't show this entity until next embed.
                    pass
                entity.arango_vector_key = key
                entity.embedding_status = "embedded"
                embedded += 1
            except Exception:
                entity.embedding_status = "retryable_failed"
        if embedded:
            await self.db.commit()
        return embedded

    @staticmethod
    def _extract_json(text: str) -> dict:
        match = re.search(r"\{.*\}", text.strip(), re.DOTALL)
        if not match:
            return {}
        try:
            return json.loads(match.group(0))
        except Exception:
            return {}

    async def backfill_entity_refs(self, character_id: str) -> dict:
        """For each existing Entity, find chunks whose `content` mentions
        its canonical_name or any alias, and add the entity_id to that
        chunk's entity_ids array (if not already present).

        Without this, the LLM-extraction pass only writes entity_ids onto
        the ~600 sampled chunks; remaining chunks (the other 94% of the
        corpus) stay un-tagged even when they obviously reference the same
        people/places. This kills downstream relationship extraction
        (which filters chunks ≥ 2 entity_ids → only 3% of chunks qualify).
        Run once at the end of entity extraction to densify the graph.
        """
        from sqlalchemy import text

        # Pull entities with their aliases.
        entities = (await self.db.execute(
            select(Entity).where(Entity.character_id == UUID(character_id))
        )).scalars().all()
        if not entities:
            return {"entities_scanned": 0, "chunks_updated": 0}

        scanned = 0
        total_updates = 0
        # One SQL UPDATE per entity. For each, build a name list and OR
        # them as ILIKE patterns.
        for entity in entities:
            names: set[str] = set()
            if entity.canonical_name:
                names.add(entity.canonical_name)
            for alias in entity.aliases or []:
                if isinstance(alias, str):
                    names.add(alias)
            # Filter out high-recall noise: pure punctuation, single chars
            # for non-CJK alphabets, very-short pronouns that match
            # everything ("我"/"你"/"他"/"她" appear in nearly every chat
            # chunk and would link every chunk to a single person entity,
            # destroying ranking signal).
            STOPWORDS = {"我", "你", "他", "她", "它", "我们", "你们", "他们",
                          "the", "a", "an", "i", "you", "he", "she", "it"}
            names = {
                n for n in names
                if n and len(n) >= 2 and n.lower() not in STOPWORDS
                and not n.startswith("[") and not n.startswith("/")
            }
            if not names:
                continue
            scanned += 1
            # Postgres JSONB: append entity_id to array if not already present.
            # asyncpg can't infer the element type of an empty / mixed
            # array; build a single regex pattern joined with `|` and use
            # ILIKE-style match via lower(content) ~* pattern.
            escaped = [
                n.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("|", "\\|").replace(".", "\\.").replace("*", "\\*").replace("+", "\\+").replace("?", "\\?").replace("[", "\\[").replace("]", "\\]")
                for n in names
            ]
            pattern = "(" + "|".join(escaped) + ")"
            sql = text("""
                UPDATE memory_chunks
                SET entity_ids = entity_ids || to_jsonb(CAST(:entity_id_str AS text))
                WHERE character_id = CAST(:cid AS uuid)
                  AND content ~* CAST(:pattern AS text)
                  AND NOT (entity_ids ? CAST(:entity_id_str AS text))
            """)
            res = await self.db.execute(
                sql,
                {
                    "entity_id_str": str(entity.id),
                    "cid": str(character_id),
                    "pattern": pattern,
                },
            )
            total_updates += res.rowcount or 0

        await self.db.commit()
        return {
            "entities_scanned": scanned,
            "chunks_updated": total_updates,
        }

    async def dedupe_by_embedding(
        self,
        character_id: str,
        threshold: float = 0.85,
    ) -> dict:
        """Merge same-type entities whose canonical-name embeddings have
        cosine similarity ≥ threshold. The highest-confidence (tiebreak:
        most aliases, then longest name) row in each cluster absorbs the
        rest; aliases union, chunk.entity_ids references migrate, and
        Arango mirror rows for losers get deleted.

        Run after a build pass — the LLM happily emits "想念"/"想你"/"想你了"
        as separate emotion entities; this merges them into one canonical
        emotion node so graph_overview / expand_related don't show 5
        near-duplicate concepts.
        """
        import numpy as np
        from app.models import MemoryChunk
        from app.services.arango_graph_service import vertex_collection_for_entity

        await self._ensure_overrides()

        # Pull all entities with embeddings from Arango (cheap one-shot AQL).
        try:
            self.graph.ensure_schema()
            cur = self.graph.db.aql.execute(
                """
                FOR d IN @@collection
                  FILTER d.character_id == @cid
                  RETURN { key: d._key, embedding: d.embedding, entity_type: d.entity_type }
                """,
                bind_vars={
                    "@collection": "entities_vectors",
                    "cid": str(character_id),
                },
            )
            embeddings_by_key: dict[str, list[float]] = {}
            type_by_key: dict[str, str] = {}
            for row in cur:
                if row.get("embedding"):
                    embeddings_by_key[row["key"]] = row["embedding"]
                    type_by_key[row["key"]] = row.get("entity_type") or ""
        except Exception:
            return {"error": "arango_unreachable", "merged": 0, "deleted": 0}

        if not embeddings_by_key:
            return {"merged": 0, "deleted": 0, "kept": 0}

        # Pull postgres rows so we can compare confidence/aliases for tiebreaking.
        rows = (await self.db.execute(
            select(Entity).where(Entity.character_id == UUID(character_id))
        )).scalars().all()
        entity_by_key: dict[str, Entity] = {
            (e.arango_vector_key or ""): e for e in rows if e.arango_vector_key
        }

        merged_pairs = 0
        deleted_ids: list[UUID] = []
        # Migration map: loser_id_str → winner_id_str. Applied to chunk.entity_ids
        # in one sweep at the end so we don't re-fetch chunks per merge.
        migration: dict[str, str] = {}

        # Cluster within each entity_type so a person doesn't accidentally
        # absorb a phrase / event with similar embedding.
        from collections import defaultdict
        by_type: dict[str, list[str]] = defaultdict(list)
        for k, t in type_by_key.items():
            by_type[t].append(k)

        for etype, keys in by_type.items():
            if len(keys) < 2:
                continue
            mat = np.asarray([embeddings_by_key[k] for k in keys], dtype=np.float32)
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            normed = mat / norms
            sim = normed @ normed.T  # M×M
            np.fill_diagonal(sim, 0.0)

            # Greedy clustering: scan rows, take highest-sim un-merged neighbour.
            assigned: set[int] = set()
            for i in range(len(keys)):
                if i in assigned:
                    continue
                # Find peers above threshold
                peers = [j for j in range(len(keys)) if j != i and j not in assigned and sim[i][j] >= threshold]
                if not peers:
                    continue
                # Build cluster (i + peers).
                cluster_idx = [i] + peers
                cluster_keys = [keys[k] for k in cluster_idx]
                cluster_entities = [entity_by_key.get(k) for k in cluster_keys]
                cluster_entities = [e for e in cluster_entities if e is not None]
                if len(cluster_entities) < 2:
                    continue
                # Pick winner: highest confidence > most aliases > longest name > id stable.
                winner = max(
                    cluster_entities,
                    key=lambda e: (
                        e.confidence or 0,
                        len(e.aliases or []),
                        len(e.canonical_name or ""),
                    ),
                )
                losers = [e for e in cluster_entities if e.id != winner.id]
                if not losers:
                    continue
                # Combine aliases on winner.
                all_aliases = set(winner.aliases or [])
                for l in losers:
                    all_aliases.update(l.aliases or [])
                    all_aliases.add(l.canonical_name)
                winner.aliases = sorted(a for a in all_aliases if a and a != winner.canonical_name)
                for l in losers:
                    migration[str(l.id)] = str(winner.id)
                    deleted_ids.append(l.id)
                    # Best-effort Arango cleanup of loser's mirror copies.
                    try:
                        self.graph.db.collection("entities_vectors").delete(
                            l.arango_vector_key, ignore_missing=True
                        )
                    except Exception:
                        pass
                    try:
                        self.graph.db.collection(
                            vertex_collection_for_entity(l.entity_type)
                        ).delete(l.arango_vector_key, ignore_missing=True)
                    except Exception:
                        pass
                # Mark all in cluster as assigned so they aren't seeds again.
                for k in cluster_idx:
                    assigned.add(k)
                merged_pairs += len(losers)

        # Migrate FK references from losers → winners *before* deleting.
        if migration:
            from app.models import Relationship, UserPreference
            from sqlalchemy import delete as sql_delete

            # 1) chunk.entity_ids JSONB array
            chunks = (await self.db.execute(
                select(MemoryChunk).where(MemoryChunk.character_id == UUID(character_id))
            )).scalars().all()
            for ch in chunks:
                ids = list(ch.entity_ids or [])
                changed = False
                new_ids: list[str] = []
                for i in ids:
                    if i in migration:
                        replacement = migration[i]
                        if replacement not in new_ids:
                            new_ids.append(replacement)
                        changed = True
                    elif i not in new_ids:
                        new_ids.append(i)
                if changed:
                    ch.entity_ids = new_ids

            # 2) memory_relationships.from_entity_id / to_entity_id (FK).
            # Drop self-loop relationships that emerge when both endpoints
            # collapse onto the same winner.
            rels = (await self.db.execute(
                select(Relationship).where(Relationship.character_id == UUID(character_id))
            )).scalars().all()
            rel_drops: list[UUID] = []
            for r in rels:
                f = str(r.from_entity_id)
                t = str(r.to_entity_id)
                f_new = migration.get(f, f)
                t_new = migration.get(t, t)
                if f_new == t_new:
                    rel_drops.append(r.id)
                    continue
                if f_new != f:
                    r.from_entity_id = UUID(f_new)
                if t_new != t:
                    r.to_entity_id = UUID(t_new)
            if rel_drops:
                await self.db.execute(
                    sql_delete(Relationship).where(Relationship.id.in_(rel_drops))
                )

            # 3) user_preferences.target_entity_id (FK, nullable).
            prefs = (await self.db.execute(
                select(UserPreference).where(
                    UserPreference.character_id == UUID(character_id),
                    UserPreference.target_entity_id.isnot(None),
                )
            )).scalars().all()
            for p in prefs:
                pid = str(p.target_entity_id)
                if pid in migration:
                    p.target_entity_id = UUID(migration[pid])

            # 4) Now safe to delete losers.
            await self.db.execute(
                sql_delete(Entity).where(Entity.id.in_(deleted_ids))
            )

        await self.db.commit()
        return {
            "merged": merged_pairs,
            "deleted": len(deleted_ids),
            "kept": len(rows) - len(deleted_ids),
        }


# ─────────────── Noise filters ───────────────

# ISO 8601 datetime with optional T/space + Z/offset; covers 2025-09-14T12:11:40.000Z
_ISO_DT_RE = re.compile(r"^\s*\d{4}-\d{2}-\d{2}[T\s]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?\s*$")
# UUID 8-4-4-4-12
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
# Bare URL / file path / hex hash
_URL_RE = re.compile(r"^(https?://|wxapp://|file://|/[^\s]{4,}|[A-Za-z]:\\)")
_HEX_RE = re.compile(r"^[0-9a-f]{16,}$", re.IGNORECASE)
# Generic event names that get extracted from XML structures rather than
# real life events. These descriptions are too abstract to graph-link.
_GENERIC_EVENT_NAMES = {
    "微信消息发送", "消息发送", "消息接收", "图片附件",
    "视频附件", "语音消息", "文件附件", "文件传输",
    "聊天记录", "对话记录", "消息时间戳",
}


def _is_noise_entity(entity_type: str, name: str) -> bool:
    """Filter LLM-extracted entity rows that aren't real graph nodes.

    The LLM-from-chat-XML failure mode: each <msg> tag has a CreateTime
    timestamp. The extractor sometimes treats those as `event` entities
    with summary "素材中记录的一个时间点". Hundreds of these end up
    crowding the persons/places graph view. Same for raw URLs in
    forwarded shares and UUIDs in attachment manifests.
    """
    if not name:
        return True
    name = name.strip()
    if len(name) > 32:  # canonical_name should be short
        return True
    if _ISO_DT_RE.match(name):
        return True
    if _UUID_RE.match(name):
        return True
    if _URL_RE.match(name):
        return True
    if _HEX_RE.match(name):
        return True
    # Pure-digit "timestamps" or "indexes" that aren't years.
    if name.isdigit() and not (1900 <= int(name) <= 2100):
        return True
    if entity_type == "event" and name in _GENERIC_EVENT_NAMES:
        return True
    return False
