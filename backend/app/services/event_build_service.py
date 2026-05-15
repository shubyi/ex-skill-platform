"""Cluster MemoryChunk rows into MemoryEvent rows.

The chunk pipeline produces 900-char shards and a salience score per shard.
Useful for retrieval, but too granular for "what happened" — chats and
narratives unfold across many shards. This service walks the chunks in
chronological order (per source fragment), groups them into bounded windows,
asks the LLM to write a single {title, summary, significance, participants}
record per window, persists each as a MemoryEvent row, and embeds the summary
into the memory_events_vectors collection so chat-time recall can hit events
directly instead of just shards.

Cluster boundary heuristic (kept simple — V1):
- Hard split when source_fragment_id changes (one fragment ≈ one upload).
- Hard split when ≥ MAX_CHUNKS_PER_CLUSTER chunks accumulate.
- Hard split when adjacent chunks are > MAX_TIME_GAP_HOURS apart (uses
  chunk.created_at as a proxy when the chat-message timestamps weren't
  parsed into a structured field).

Idempotency: a cluster whose source_chunk_ids exactly match an existing
MemoryEvent row is skipped, so this can be re-run after partial failure.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta
from uuid import UUID

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import MemoryCandidate, MemoryChunk, MemoryEvent
from app.services.arango_graph_service import ArangoGraphService
from app.services.cluster_importance import (
    blend_with_percentile,
    percentile_normalize,
    score_cluster,
)
from app.services.extractor_llm import extractor_chat
from app.services.runtime_settings import effective_settings
from app.services.salience_scorer import score_chunk
from app.services.siliconflow_client import SiliconFlowClient

MAX_CHUNKS_PER_CLUSTER = 8
MAX_TIME_GAP_HOURS = 6
# Per-chunk truncation for the cluster prompt. Chat-session chunks can be
# 8k+ chars individually, which when 8 are joined produces 60k+ char
# prompts — mimo's TTFT degrades sharply on those. 600 chars × 8 = ~5k
# total prompt is the sweet spot for both speed and signal.
PROMPT_CHUNK_CHAR_LIMIT = 600
PROMPT_TOTAL_CHAR_LIMIT = 5000
# Commit every N successful event summaries so progress is visible mid-run
# instead of one big commit at the end of all clusters.
EVENT_COMMIT_BATCH = 30
# Defaults for cluster importance filtering — overridable per-character via
# runtime_settings. The score thresholds split clusters into three tiers:
#   final >= event_min_importance_score → LLM summary + MemoryEvent
#   final >= event_candidate_floor      → MemoryCandidate (no LLM)
#   final <  event_candidate_floor      → dropped
DEFAULT_EVENT_MAX_COUNT = 200
DEFAULT_EVENT_MIN_SCORE = 80
DEFAULT_EVENT_CANDIDATE_FLOOR = 60


class EventBuildService:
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

    async def build_events(self, character_id: str) -> dict:
        await self._ensure_overrides()
        chunks = await self._fetch_chunks(character_id)
        if not chunks:
            return {"chunks": 0, "clusters": 0, "events_created": 0, "embedded": 0, "errors": 0}

        clusters = self._cluster(chunks)
        existing_keys = await self._existing_source_keys(character_id)

        # Score clusters by importance and keep only the top-N most-likely
        # meaningful ones. Without this, a 9k-chunk chat history blows up
        # into 1200+ clusters and stage 2 burns 2 hours of LLM tokens to
        # summarize "嗯嗯" / "哦哦" filler. The chunks themselves stay
        # vector-searchable for chat-time recall — they just don't all
        # become standalone events.
        max_count = int(getattr(self.settings, "event_max_count", DEFAULT_EVENT_MAX_COUNT))
        min_score = int(getattr(self.settings, "event_min_importance_score", DEFAULT_EVENT_MIN_SCORE))
        candidate_floor = int(getattr(self.settings, "event_candidate_floor", DEFAULT_EVENT_CANDIDATE_FLOOR))
        # Score every cluster against corpus centroid in numpy. Heavy lifting
        # (~9k embeddings → 1024-D matrix → 1200 cluster centroids) lives in
        # to_thread so the event loop stays responsive — pure-Python loops
        # over this much data block other requests for 20-30s.
        scored = await asyncio.to_thread(
            self._score_clusters_vectorized, character_id, clusters
        )

        # Tier A — final >= min_score → MemoryEvent via LLM summarisation.
        # Capped at max_count and filtered against existing source-key set.
        todo = [r for r in scored if r["final"] >= min_score][:max_count]
        todo = [r for r in todo if self._cluster_key(r["cluster"]) not in existing_keys]

        # Tier B — candidate_floor <= final < min_score → MemoryCandidate.
        # No LLM call: payload carries enough preview info that the
        # promotion service can later promote it on recurrence.
        candidate_rows = [
            r for r in scored if candidate_floor <= r["final"] < min_score
        ]
        existing_cand_keys = await self._existing_candidate_chunk_keys(character_id)
        candidate_rows = [
            r for r in candidate_rows
            if self._cluster_key(r["cluster"]) not in existing_cand_keys
        ]
        candidates_created = await self._write_candidates(character_id, candidate_rows)

        if not todo:
            return {
                "chunks": len(chunks),
                "clusters": len(clusters),
                "selected": 0,
                "candidates_created": candidates_created,
                "events_created": 0,
                "embedded": 0,
                "merged": 0,
                "errors": 0,
            }

        # Concurrent LLM calls bounded by extract_concurrency. Process in
        # rolling batches of EVENT_COMMIT_BATCH so events become visible in
        # Postgres mid-run (the previous version held everything in a single
        # asyncio.gather → one big commit, which made 1200-cluster runs look
        # frozen for 30+ minutes on slow LLM endpoints).
        concurrency = max(1, int(getattr(self.settings, "extract_concurrency", 5)))

        created = 0
        errors = 0
        new_events: list[MemoryEvent] = []

        for round_start in range(0, len(todo), EVENT_COMMIT_BATCH):
            sub_todo = todo[round_start : round_start + EVENT_COMMIT_BATCH]
            sem = asyncio.Semaphore(concurrency)

            async def _summarize_one(cluster):
                async with sem:
                    return await self._llm_summarize_cluster(character_id, cluster)

            results = await asyncio.gather(
                *[_summarize_one(r["cluster"]) for r in sub_todo], return_exceptions=True
            )

            round_added = 0
            for row, event in zip(sub_todo, results):
                if isinstance(event, Exception) or event is None:
                    if isinstance(event, Exception):
                        errors += 1
                    continue
                self.db.add(event)
                new_events.append(event)
                created += 1
                round_added += 1
            if round_added:
                await self.db.flush()
                await self.db.commit()

        embed_stats = await self._embed_events(character_id, new_events)

        # Phase 2 — LLM second-opinion judge. Optional; off by default.
        # Only runs on freshly-created (still 'active') events from this run.
        judge_stats = {"judged": 0, "archived": 0}
        if bool(getattr(self.settings, "event_llm_judge_enabled", False)):
            active_new = [e for e in new_events if e.status == "active"]
            judge_stats = await self._llm_judge_events(active_new)
        return {
            "chunks": len(chunks),
            "clusters": len(clusters),
            "selected": len(todo),
            "candidates_created": candidates_created,
            "events_created": created,
            "embedded": embed_stats.get("embedded", 0),
            "merged": embed_stats.get("merged", 0),
            "judged": judge_stats.get("judged", 0),
            "archived_by_judge": judge_stats.get("archived", 0),
            "errors": errors,
        }

    async def _fetch_chunks(self, character_id: str) -> list[MemoryChunk]:
        result = await self.db.execute(
            select(MemoryChunk)
            .where(MemoryChunk.character_id == UUID(character_id))
            .order_by(MemoryChunk.source_fragment_id.asc().nullslast(), MemoryChunk.created_at.asc())
        )
        return list(result.scalars().all())

    async def preview_cluster_scores(
        self, character_id: str, top_n: int = 50
    ) -> dict:
        """Diagnostic: cluster chunks, score importance, return distribution
        and the top-N clusters with breakdown — no LLM calls, no DB writes.

        Used to tune `event_max_count` / `event_min_importance_score`
        without burning event extraction time. The histogram makes it
        easy to spot where the natural cutoff lives in your corpus.
        """
        await self._ensure_overrides()
        chunks = await self._fetch_chunks(character_id)
        if not chunks:
            return {
                "total_chunks": 0,
                "total_clusters": 0,
                "score_distribution": {},
                "thresholds": {},
                "clusters": [],
            }

        clusters = self._cluster(chunks)
        # Score with the same vectorised helper used by build_events. Heavy
        # numpy work runs in a thread so the diagnostic doesn't block the
        # uvicorn event loop (which is what made earlier diagnostic calls
        # freeze the entire backend).
        scored = await asyncio.to_thread(
            self._score_clusters_vectorized, character_id, clusters
        )
        # have_embeddings = at least one cluster got a non-zero uniqueness
        # or recurrence; if Arango was unreachable everything is neutral.
        have_embeddings = any(
            r["breakdown"].get("uniqueness", 0) > 0
            or r["breakdown"].get("recurrence", 0) > 0
            for r in scored
        )

        rows: list[dict] = []
        for r in scored:
            cluster = r["cluster"]
            speakers: set[str] = set()
            time_range: list[str | None] = [None, None]
            for c in cluster:
                meta = c.meta or {}
                for sp in (meta.get("speakers") or []):
                    if sp:
                        speakers.add(str(sp))
                tr = meta.get("time_range") or []
                if isinstance(tr, list) and len(tr) == 2:
                    if not time_range[0] or (tr[0] and str(tr[0]) < str(time_range[0])):
                        time_range[0] = str(tr[0]) if tr[0] else time_range[0]
                    if not time_range[1] or (tr[1] and str(tr[1]) > str(time_range[1])):
                        time_range[1] = str(tr[1]) if tr[1] else time_range[1]
            sample_chunk = (cluster[0].content or "")[:240] if cluster else ""
            rows.append({
                "score": r["final"],
                "raw": r["raw"],
                "percentile": r["percentile"],
                "cluster_type": r["cluster_type"],
                "breakdown": r["breakdown"],
                "size": len(cluster),
                "speakers": sorted(speakers),
                "time_range": time_range,
                "preview": sample_chunk,
            })

        # Histogram — coarse bins so the shape is obvious at a glance.
        bins = {
            "0-19": 0, "20-39": 0, "40-59": 0, "60-79": 0, "80-100": 0,
        }
        for r in rows:
            sc = r["score"]
            if sc < 20: bins["0-19"] += 1
            elif sc < 40: bins["20-39"] += 1
            elif sc < 60: bins["40-59"] += 1
            elif sc < 80: bins["60-79"] += 1
            else: bins["80-100"] += 1

        max_count = int(getattr(self.settings, "event_max_count", DEFAULT_EVENT_MAX_COUNT))
        min_score = int(getattr(self.settings, "event_min_importance_score", DEFAULT_EVENT_MIN_SCORE))
        candidate_floor = int(getattr(self.settings, "event_candidate_floor", DEFAULT_EVENT_CANDIDATE_FLOOR))
        # Tier dispatch projection — how would the current thresholds split
        # this corpus today? Useful for tuning candidate_floor / min_score
        # without actually running build_events.
        tier_event = sum(1 for r in rows if r["score"] >= min_score)
        tier_event_capped = min(tier_event, max_count)
        tier_candidate = sum(
            1 for r in rows if candidate_floor <= r["score"] < min_score
        )
        tier_dropped = sum(1 for r in rows if r["score"] < candidate_floor)

        return {
            "total_chunks": len(chunks),
            "total_clusters": len(clusters),
            "have_embeddings": have_embeddings,
            "score_distribution": bins,
            "thresholds": {
                "current_event_max_count": max_count,
                "current_event_min_importance_score": min_score,
                "current_event_candidate_floor": candidate_floor,
                "tier_event_total": tier_event,
                "tier_event_after_cap": tier_event_capped,
                "tier_candidate_total": tier_candidate,
                "tier_dropped_total": tier_dropped,
            },
            "clusters": rows[: max(1, top_n)],
        }

    def _score_clusters_vectorized(
        self, character_id: str, clusters: list[list[MemoryChunk]]
    ) -> list[dict]:
        """Score every cluster on the 5-dimensional model + percentile-
        normalised final score. Returns dicts with shape:
            {
              "cluster_type": "event"|"preference"|...,
              "raw": 0-100, "percentile": 0-100, "final": 0-100,
              "breakdown": {emotional, relationship, future, uniqueness, recurrence},
              "cluster": [...MemoryChunk]
            }
        Sorted high-to-low by `final`. Built once per build run.
        """
        # Step 1 — pull every active chunk's embedding into one numpy matrix
        # so we can compute centroid + pairwise similarity without N+1
        # network round-trips.
        embeddings_map = self._fetch_chunk_embeddings(character_id)
        emb_mat: np.ndarray | None = None
        key_to_idx: dict[str, int] = {}
        if embeddings_map:
            keys = list(embeddings_map.keys())
            try:
                emb_mat = np.asarray(
                    [embeddings_map[k] for k in keys], dtype=np.float32
                )
                key_to_idx = {k: i for i, k in enumerate(keys)}
            except Exception:
                emb_mat = None

        # Step 2 — build M×D cluster centroids (M = num clusters).
        if emb_mat is not None and key_to_idx:
            dim = emb_mat.shape[1]
            cluster_centroids = np.zeros((len(clusters), dim), dtype=np.float32)
            for ci, cluster in enumerate(clusters):
                idxs = [key_to_idx.get(str(c.id)) for c in cluster]
                idxs = [i for i in idxs if i is not None]
                if idxs:
                    cluster_centroids[ci] = emb_mat[idxs].mean(axis=0)
            # Step 3 — pairwise cosine similarity between every pair of
            # centroids. Normalise rows first so dot product == cosine.
            norms = np.linalg.norm(cluster_centroids, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            normed = cluster_centroids / norms
            pairwise = normed @ normed.T  # M×M
            np.fill_diagonal(pairwise, 0.0)
        else:
            # No embeddings → uniqueness/recurrence stay neutral.
            pairwise = np.zeros((len(clusters), 0), dtype=np.float32)

        # Step 4 — score each cluster.
        raw_scores: list[float] = []
        intermediate: list[tuple[str, dict, list[MemoryChunk], list[float] | None]] = []
        for ci, cluster in enumerate(clusters):
            row = pairwise[ci] if pairwise.size and pairwise.shape[1] else np.zeros(0)
            cluster_type, raw, breakdown = score_cluster(cluster, row)
            raw_scores.append(raw)
            # Stash centroid alongside the score so MemoryCandidate rows can
            # carry it for online promotion-bridge cosine matching against
            # conversation-derived candidates.
            centroid = (
                cluster_centroids[ci].tolist()
                if emb_mat is not None and key_to_idx else None
            )
            intermediate.append((cluster_type, breakdown, cluster, centroid))

        # Step 5 — percentile normalize and blend with raw.
        percentiles = percentile_normalize(raw_scores)

        scored = [
            {
                "cluster_type": cluster_type,
                "raw": int(round(raw)),
                "percentile": int(round(pct)),
                "final": blend_with_percentile(raw, pct),
                "breakdown": breakdown,
                "cluster": cluster,
                "centroid": centroid,
            }
            for (cluster_type, breakdown, cluster, centroid), raw, pct in zip(
                intermediate, raw_scores, percentiles
            )
        ]
        scored.sort(key=lambda r: r["final"], reverse=True)
        return scored

    def _fetch_chunk_embeddings(self, character_id: str) -> dict[str, list[float]]:
        """Pull every active chunk vector for this character so we can
        compute corpus + per-cluster centroids in pure Python. Returns
        empty dict if Arango is unreachable — callers fall back to
        heuristic-only scoring."""
        try:
            self.graph.ensure_schema()
            cursor = self.graph.db.aql.execute(
                """
                FOR doc IN @@collection
                  FILTER doc.character_id == @cid
                  FILTER doc.status == "active"
                  RETURN { key: doc._key, embedding: doc.embedding }
                """,
                bind_vars={
                    "@collection": self.settings.arango_vector_collection,
                    "cid": str(character_id),
                },
            )
            return {row["key"]: row["embedding"] for row in cursor if row.get("embedding")}
        except Exception:
            return {}

    def _cluster(self, chunks: list[MemoryChunk]) -> list[list[MemoryChunk]]:
        clusters: list[list[MemoryChunk]] = []
        current: list[MemoryChunk] = []
        gap = timedelta(hours=MAX_TIME_GAP_HOURS)
        for ch in chunks:
            if current:
                last = current[-1]
                same_frag = ch.source_fragment_id == last.source_fragment_id
                too_long = len(current) >= MAX_CHUNKS_PER_CLUSTER
                too_late = (
                    ch.created_at and last.created_at and (ch.created_at - last.created_at) > gap
                )
                if not same_frag or too_long or too_late:
                    clusters.append(current)
                    current = []
            current.append(ch)
        if current:
            clusters.append(current)
        return clusters

    @staticmethod
    def _cluster_key(cluster: list[MemoryChunk]) -> str:
        return "|".join(sorted(str(c.id) for c in cluster))

    async def _existing_source_keys(self, character_id: str) -> set[str]:
        result = await self.db.execute(
            select(MemoryEvent.source_chunk_ids).where(
                MemoryEvent.character_id == UUID(character_id)
            )
        )
        keys: set[str] = set()
        for row in result.all():
            ids = row[0] or []
            if ids:
                keys.add("|".join(sorted(str(i) for i in ids)))
        return keys

    async def _existing_candidate_chunk_keys(self, character_id: str) -> set[str]:
        """Cluster-key set for existing build-tier candidates so re-running
        build_events doesn't write duplicate MemoryCandidate rows for the
        same source chunks."""
        result = await self.db.execute(
            select(MemoryCandidate.payload).where(
                MemoryCandidate.character_id == UUID(character_id),
                MemoryCandidate.status == "pending",
            )
        )
        keys: set[str] = set()
        for row in result.all():
            payload = row[0] or {}
            ids = payload.get("source_chunk_ids") or []
            if ids:
                keys.add("|".join(sorted(str(i) for i in ids)))
        return keys

    async def _write_candidates(
        self, character_id: str, scored_rows: list[dict]
    ) -> int:
        """Tier B writer — turn medium-importance clusters into pending
        MemoryCandidate rows without burning an LLM call. Promotion service
        later checks these for recurrence and promotes the survivors."""
        if not scored_rows:
            return 0
        cand_type_for = {
            "event": "event",
            "emotion": "event",
            "conversation": "event",
            "preference": "preference",
            "fact": "fact",
            "relationship": "relationship",
        }
        added = 0
        for r in scored_rows:
            cluster = r["cluster"]
            preview = (cluster[0].content or "")[:240] if cluster else ""
            speakers: set[str] = set()
            for c in cluster:
                meta = c.meta or {}
                for sp in (meta.get("speakers") or []):
                    if sp:
                        speakers.add(str(sp))
            cand = MemoryCandidate(
                character_id=UUID(character_id),
                conversation_id=None,
                candidate_type=cand_type_for.get(r["cluster_type"], "event"),
                payload={
                    "source": "build",
                    "cluster_type": r["cluster_type"],
                    "title": f"[{r['cluster_type']}] {preview[:60]}",
                    "preview": preview,
                    "size": len(cluster),
                    "speakers": sorted(speakers),
                    "source_chunk_ids": [str(c.id) for c in cluster],
                    # Centroid (mean of cluster's chunk embeddings) — used by
                    # MemoryPromotionService to bridge conversation candidates
                    # to build-tier candidates via cosine similarity.
                    "centroid": r.get("centroid"),
                },
                score=int(r["final"]),
                score_breakdown={**r["breakdown"], "raw": r["raw"], "percentile": r["percentile"]},
                recurrence_count=1,
                status="pending",
            )
            self.db.add(cand)
            added += 1
        if added:
            await self.db.flush()
            await self.db.commit()
        return added

    async def _llm_summarize_cluster(
        self, character_id: str, cluster: list[MemoryChunk]
    ) -> MemoryEvent | None:
        text_block = "\n\n".join(
            f"[{i}] {(ch.content or '')[:PROMPT_CHUNK_CHAR_LIMIT]}"
            for i, ch in enumerate(cluster)
        )[:PROMPT_TOTAL_CHAR_LIMIT]

        prompt = f"""
你是事件聚合器。下面是按时间排序的对话/素材片段，请提炼成 **一个事件**。
严格输出 JSON：
{{"events":[{{"title":"事件标题","summary":"3-5 句话总结","significance":"为什么重要","participants":["人名"],"time_hint":"出现的相对时间表述（可空）"}}]}}

只输出 JSON，不要解释，不要 markdown 包裹。

素材：
{text_block}
""".strip()

        response = await extractor_chat(
            self.settings,
            self.siliconflow,
            messages=[
                {"role": "system", "content": "你擅长把对话片段抽象为关键事件。只输出 JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            top_p=0.7,
            stream=False,
            enable_thinking=False,
        )
        content = response["choices"][0]["message"]["content"]
        data = _safe_json(content)
        if not isinstance(data, dict):
            return None
        events = data.get("events") if isinstance(data.get("events"), list) else []
        if not events:
            return None
        first = events[0]
        if not isinstance(first, dict):
            return None
        title = (first.get("title") or "").strip()
        summary = (first.get("summary") or "").strip()
        if not title or not summary:
            return None
        significance = (first.get("significance") or "").strip() or None
        participants = [p for p in (first.get("participants") or []) if isinstance(p, str)]

        # Use chunk.created_at bookends as the temporal anchor — the LLM's
        # time_hint is captured in meta for traceability but isn't authoritative.
        timestamps = [c.created_at for c in cluster if c.created_at]
        time_start = min(timestamps) if timestamps else None
        time_end = max(timestamps) if timestamps else None

        joined_text = "\n".join((c.content or "") for c in cluster)
        salience = score_chunk(joined_text)

        return MemoryEvent(
            character_id=UUID(character_id),
            title=title[:255],
            summary=summary,
            significance=significance,
            participants=participants[:10],
            source_chunk_ids=[str(c.id) for c in cluster],
            time_start=time_start,
            time_end=time_end,
            salience_score=salience,
            confidence=int(first.get("confidence") or 60),
            embedding_status="pending",
            status="active",
            meta={
                "time_hint": (first.get("time_hint") or None),
                "cluster_size": len(cluster),
            },
        )

    async def _embed_events(self, character_id: str, events: list[MemoryEvent]) -> dict:
        pending = [e for e in events if e.embedding_status == "pending"]
        if not pending:
            return {"embedded": 0, "merged": 0}
        texts = [f"{e.title}: {e.summary}" for e in pending]
        try:
            response = await self.siliconflow.create_embeddings(texts)
            vectors = [item["embedding"] for item in response["data"]]
        except Exception:
            return {"embedded": 0, "merged": 0}

        embedded = 0
        merged = 0
        for event, vector in zip(pending, vectors):
            try:
                # ── Dedupe by similarity: if any *active* event already
                # embedded for this character is ≥ 0.9 cosine similar to the
                # new one, merge into it instead of writing a duplicate row.
                similar = self.graph.find_similar(
                    "memory_events_vectors", str(character_id), vector,
                    threshold=float(getattr(self.settings, "promotion_merge_threshold", 0.9)),
                    exclude_key=str(event.id),
                )
                if similar:
                    other_id = similar.get("memory_event_id") or similar.get("_key")
                    if other_id:
                        try:
                            other_row = await self.db.get(MemoryEvent, UUID(str(other_id)))
                        except (ValueError, AttributeError):
                            other_row = None
                        if other_row and other_row.id != event.id:
                            other_row.source_chunk_ids = list({
                                *(other_row.source_chunk_ids or []),
                                *(event.source_chunk_ids or []),
                            })
                            other_row.salience_score = max(
                                other_row.salience_score or 0, event.salience_score or 0
                            )
                            existing_meta = other_row.meta or {}
                            other_row.meta = {
                                **existing_meta,
                                "merged_count": (existing_meta.get("merged_count") or 0) + 1,
                            }
                            event.status = "merged"
                            event.embedding_status = "merged"
                            event.meta = {
                                **(event.meta or {}),
                                "merged_into": str(other_row.id),
                                "merge_similarity": float(similar.get("similarity") or 0),
                            }
                            merged += 1
                            continue

                key = str(event.id)
                self.graph.upsert_event_vector(
                    {
                        "_key": key,
                        "memory_event_id": str(event.id),
                        "character_id": str(event.character_id),
                        "title": event.title,
                        "summary": event.summary,
                        "significance": event.significance,
                        "participants": event.participants,
                        "salience_score": event.salience_score,
                        "embedding": vector,
                        "embedding_model": self.settings.siliconflow_embedding_model,
                        "embedding_dim": self.settings.siliconflow_embedding_dimensions,
                        "status": "active",
                    }
                )
                event.arango_vector_key = key
                event.embedding_status = "embedded"
                embedded += 1
            except Exception:
                event.embedding_status = "retryable_failed"
        if embedded or merged:
            await self.db.commit()
        return {"embedded": embedded, "merged": merged}


    async def _llm_judge_events(self, events: list[MemoryEvent]) -> dict:
        """Phase 2: ask the LLM to second-opinion the highest-scored events.
        Per-event judgment: {memory_type, importance 0-100, reason,
        future_usefulness 0-100, should_store bool}. Events the LLM rejects
        get status='archived' so they're skipped at retrieval time.

        Batched K events per call to amortise LLM overhead.
        """
        if not events:
            return {"judged": 0, "archived": 0}
        top_n = int(getattr(self.settings, "event_llm_judge_top_n", 50))
        batch_size = max(1, int(getattr(self.settings, "event_llm_judge_batch_size", 5)))
        # Sort by salience desc — judge the most-likely-meaningful ones first.
        ordered = sorted(events, key=lambda e: (e.salience_score or 0), reverse=True)[:top_n]
        if not ordered:
            return {"judged": 0, "archived": 0}

        concurrency = max(1, int(getattr(self.settings, "extract_concurrency", 5)))
        sem = asyncio.Semaphore(concurrency)

        batches = [ordered[i:i + batch_size] for i in range(0, len(ordered), batch_size)]

        async def _judge_one_batch(batch: list[MemoryEvent]):
            async with sem:
                return await self._llm_judge_batch(batch)

        results = await asyncio.gather(
            *[_judge_one_batch(b) for b in batches], return_exceptions=True
        )

        judged = 0
        archived = 0
        for batch, judgments in zip(batches, results):
            if isinstance(judgments, Exception) or not judgments:
                continue
            # Pair by index — judgments[i] applies to batch[i].
            for ev, judgment in zip(batch, judgments):
                if not isinstance(judgment, dict):
                    continue
                ev.meta = {
                    **(ev.meta or {}),
                    "judge": {
                        "memory_type": str(judgment.get("memory_type") or "")[:32],
                        "importance": int(judgment.get("importance") or 0),
                        "future_usefulness": int(judgment.get("future_usefulness") or 0),
                        "reason": str(judgment.get("reason") or "")[:240],
                    },
                }
                judged += 1
                if judgment.get("should_store") is False:
                    ev.status = "archived"
                    archived += 1
        if judged:
            await self.db.commit()
        return {"judged": judged, "archived": archived}

    async def _llm_judge_batch(self, batch: list[MemoryEvent]) -> list[dict] | None:
        items = [
            {
                "index": i,
                "title": (ev.title or "")[:200],
                "summary": (ev.summary or "")[:600],
                "significance": (ev.significance or "")[:200],
            }
            for i, ev in enumerate(batch)
        ]
        prompt = f"""
你是记忆质量评审。下面是若干已抽取的事件，请逐个判断它是否值得作为长期记忆保留。
对每个事件输出严格 JSON：
{{"judgments":[{{"index":0,"memory_type":"event|preference|fact|relationship|emotion","importance":0-100,"future_usefulness":0-100,"reason":"一句话解释","should_store":true/false}}, ...]}}

判断标准：
- 是不是对方会在未来对话里再次相关的内容（preferences/facts > one-shot 闲聊）
- 是否有具体的人名、地点、时间、承诺、关系节点
- 重复且没有新信息的内容应当 should_store=false
- 单纯的情绪宣泄但没有事件本体的应当 importance 较低

事件列表：
{json.dumps(items, ensure_ascii=False)}

只输出 JSON。
""".strip()

        try:
            response = await extractor_chat(
                self.settings,
                self.siliconflow,
                messages=[
                    {"role": "system", "content": "你只能输出严格 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                top_p=0.5,
                stream=False,
                enable_thinking=False,
            )
            data = _safe_json(response["choices"][0]["message"]["content"])
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        out = data.get("judgments") if isinstance(data.get("judgments"), list) else []
        # Normalise: align by index, fill missing with None so caller can skip.
        by_index: dict[int, dict] = {}
        for j in out:
            if isinstance(j, dict) and isinstance(j.get("index"), int):
                by_index[j["index"]] = j
        return [by_index.get(i) for i in range(len(batch))]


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
