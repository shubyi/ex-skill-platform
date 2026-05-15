from __future__ import annotations

import asyncio
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import CharacterSource, MemoryChunk, SourceFragment
from app.services.arango_graph_service import ArangoGraphService
from app.services.chunking import split_fragment
from app.services.salience_scorer import score_chunk
from app.services.siliconflow_client import SiliconFlowClient


class CharacterBuildService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
        self.siliconflow = SiliconFlowClient()
        self.graph = ArangoGraphService()

    async def build_memory_chunks(self, character_id: str) -> dict:
        # Pull source_type alongside each fragment so the chunker router can
        # pick the right strategy (chat-session / document / recursive). Old
        # path fed only fragment.clean_text into a regex splitter — see
        # services/chunking/ for the format-aware replacement.
        result = await self.db.execute(
            select(SourceFragment, CharacterSource.source_type)
            .join(CharacterSource, CharacterSource.id == SourceFragment.source_id, isouter=True)
            .where(SourceFragment.character_id == UUID(character_id))
            .order_by(SourceFragment.created_at.asc())
        )
        rows = list(result.all())
        created = 0
        per_strategy: dict[str, int] = {}
        for fragment, source_type in rows:
            chunks = split_fragment(
                fragment.clean_text or "",
                source_type=source_type,
                source_meta=fragment.meta or {},
            )
            for idx, chunk in enumerate(chunks):
                content = chunk.content
                exists = await self.db.execute(
                    select(MemoryChunk).where(
                        MemoryChunk.source_fragment_id == fragment.id,
                        MemoryChunk.content == content,
                    )
                )
                if exists.scalar_one_or_none():
                    continue
                # chunker.meta carries strategy + speakers + time_range / heading_path.
                # Stamp the legacy `builder` field too so old admin queries keep working.
                chunk_meta = {**chunk.meta, "builder": "format_aware"}
                strategy = chunk_meta.get("chunk_strategy", "recursive")
                per_strategy[strategy] = per_strategy.get(strategy, 0) + 1
                memory = MemoryChunk(
                    character_id=UUID(character_id),
                    source_fragment_id=fragment.id,
                    chunk_type="source_memory",
                    title=f"素材片段 {fragment.fragment_index}-{idx}",
                    content=content,
                    summary=content[:160],
                    embedding_model=self.settings.siliconflow_embedding_model,
                    embedding_dim=self.settings.siliconflow_embedding_dimensions,
                    embedding_status="pending",
                    salience_score=score_chunk(content),
                    confidence=60,
                    evidence_refs=[{"source_fragment_id": str(fragment.id), "quote": content[:240]}],
                    meta=chunk_meta,
                )
                self.db.add(memory)
                created += 1
        await self.db.commit()
        # Rescore every chunk for this character — cheap (<1s for thousands of
        # chunks) and ensures legacy rows from before salience scoring existed
        # also get a real value instead of the placeholder 50.
        rescored = await self._recompute_salience(character_id)
        return {
            "created": created,
            "fragments": len(rows),
            "rescored": rescored,
            "by_strategy": per_strategy,
        }

    async def _recompute_salience(self, character_id: str) -> int:
        result = await self.db.execute(
            select(MemoryChunk).where(MemoryChunk.character_id == UUID(character_id))
        )
        chunks = list(result.scalars().all())
        updated = 0
        for ch in chunks:
            new_score = score_chunk(ch.content or "")
            if ch.salience_score != new_score:
                ch.salience_score = new_score
                updated += 1
        if updated:
            await self.db.commit()
        return updated

    async def recompute_salience(self, character_id: str) -> dict:
        """Public entrypoint usable as a standalone job."""
        updated = await self._recompute_salience(character_id)
        return {"updated": updated}

    async def embed_pending_chunks(
        self,
        character_id: str,
        batch_size: int = 32,
        max_total: int | None = None,
    ) -> dict:
        """Embed *all* pending chunks via batched + concurrent API calls.

        For each round we fetch up to (concurrency × 4) batches, fire all
        SiliconFlow embedding calls in parallel via Semaphore-bounded gather,
        then sequentially write Arango vectors + Postgres state and commit
        once per round. The per-round commit keeps progress visible and
        durable; the parallel fetch dropped 9668-chunk runs from ~20 min to
        a few minutes on this hardware."""
        concurrency = max(1, int(getattr(self.settings, "extract_concurrency", 5)))

        embedded = 0
        failed = 0
        processed = 0
        batches = 0
        round_size = batch_size * concurrency * 4  # 4 batches per worker per round

        while True:
            if max_total is not None and processed >= max_total:
                break
            limit = round_size
            if max_total is not None:
                limit = min(round_size, max_total - processed)
            result = await self.db.execute(
                select(MemoryChunk)
                .where(
                    MemoryChunk.character_id == UUID(character_id),
                    MemoryChunk.embedding_status.in_(["pending", "retryable_failed"]),
                )
                .order_by(MemoryChunk.created_at.asc())
                .limit(limit)
            )
            chunks = list(result.scalars().all())
            if not chunks:
                break

            local_batches = [
                chunks[i : i + batch_size] for i in range(0, len(chunks), batch_size)
            ]
            sem = asyncio.Semaphore(concurrency)

            async def _embed_one(batch):
                async with sem:
                    try:
                        response = await self.siliconflow.create_embeddings(
                            [c.content for c in batch]
                        )
                        return [item["embedding"] for item in response["data"]]
                    except Exception as exc:
                        return exc

            results = await asyncio.gather(*[_embed_one(b) for b in local_batches])
            batches += len(local_batches)
            processed += len(chunks)

            # Sequential post-processing: SQLAlchemy session and python-arango
            # are both single-threaded, so we serialize after the network IO.
            for batch, vectors in zip(local_batches, results):
                if isinstance(vectors, Exception):
                    for chunk in batch:
                        chunk.embedding_status = "retryable_failed"
                        chunk.meta = {**(chunk.meta or {}), "embedding_error": str(vectors)[:200]}
                        failed += 1
                    continue
                for chunk, embedding in zip(batch, vectors):
                    try:
                        vector_key = str(chunk.id)
                        self.graph.upsert_memory_vector(
                            {
                                "_key": vector_key,
                                "character_id": str(chunk.character_id),
                                "memory_chunk_id": str(chunk.id),
                                "source_fragment_id": str(chunk.source_fragment_id) if chunk.source_fragment_id else None,
                                "title": chunk.title,
                                "content": chunk.content,
                                "summary": chunk.summary,
                                "chunk_type": chunk.chunk_type,
                                "embedding": embedding,
                                "embedding_model": self.settings.siliconflow_embedding_model,
                                "embedding_dim": self.settings.siliconflow_embedding_dimensions,
                                "salience_score": chunk.salience_score,
                                "confidence": chunk.confidence,
                                "emotion_tags": chunk.emotion_tags,
                                "entity_ids": chunk.entity_ids,
                                "evidence_refs": chunk.evidence_refs,
                                "status": "active",
                            }
                        )
                        try:
                            self.graph.upsert_vertex(
                                "memory_chunks",
                                {
                                    "_key": vector_key,
                                    "character_id": str(chunk.character_id),
                                    "title": chunk.title,
                                    "summary": chunk.summary,
                                    "content": chunk.content,
                                    "chunk_type": chunk.chunk_type,
                                    "salience_score": chunk.salience_score,
                                },
                            )
                        except Exception:
                            pass
                        chunk.arango_vector_key = vector_key
                        chunk.embedding_status = "embedded"
                        embedded += 1
                    except Exception as exc:
                        chunk.embedding_status = "retryable_failed"
                        chunk.meta = {**(chunk.meta or {}), "embedding_error": str(exc)[:200]}
                        failed += 1

            # Commit per round so we don't lose progress if the worker dies.
            await self.db.commit()

        return {
            "embedded": embedded,
            "failed": failed,
            "processed": processed,
            "batches": batches,
        }

