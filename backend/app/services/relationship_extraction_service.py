"""Extract Relationship rows (typed edges between two Entity rows).

Approach:
- Walk MemoryChunk rows that have ≥ 2 entity_ids (co-occurrence is the
  cheapest signal that two entities are interacting in this scene).
- Batch the chunks; ask the LLM to label the relation_type
  (parent / friend / colleague / romantic / mentor / sibling / rival / ...)
  along with a strength estimate.
- Persist Relationship rows + mirror onto Arango `associated_with` edges
  so graph_overview / expand_related light up at chat time.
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
from app.models import Entity, MemoryChunk, Relationship
from app.services.arango_graph_service import (
    ArangoGraphService,
    vertex_collection_for_entity,
)
from app.services.extractor_llm import extractor_chat
from app.services.runtime_settings import effective_settings
from app.services.siliconflow_client import SiliconFlowClient


class RelationshipExtractionService:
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
        chunks = [c for c in result.scalars().all() if (c.entity_ids or []) and len(c.entity_ids) >= 2]
        if not chunks:
            return {"chunks": 0, "relationships": 0, "errors": 0}

        entities = await self._entity_lookup(character_id)
        name_index = {e.canonical_name.lower(): e for e in entities.values()}
        for entity in list(entities.values()):
            for alias in entity.aliases or []:
                if isinstance(alias, str):
                    name_index.setdefault(alias.lower(), entity)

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

        # Concurrent batch LLM calls bounded by extract_concurrency. DB
        # writes happen sequentially after gather completes (single-session).
        concurrency = max(1, int(getattr(self.settings, "extract_concurrency", 5)))
        sem = asyncio.Semaphore(concurrency)

        async def _extract_one(batch):
            text_block = "\n".join(
                f"[{i}] {(ch.content or '')[:per_chunk_chars]}" for i, ch in enumerate(batch)
            )[:batch_char_budget]
            prompt = f"""
你是关系抽取器。素材里出现了多个实体，请抽出实体之间的**关系**。
字段：
{{"relationships":[{{"from_entity":"实体A的标准名","to_entity":"实体B的标准名","relation_type":"parent|child|sibling|friend|colleague|romantic|mentor|rival|other","strength":0-100,"evidence_chunk_indices":[0]}}]}}

规则：
- 只抽取素材里**明确表现出**的关系，不要靠常识推断。
- 同一对实体只抽一次（用最贴切的 relation_type）。
- 没有可靠关系就返回 {{"relationships": []}}。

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
                        provider=(getattr(self.settings, "relationship_provider", "") or None),
                        model_override=(getattr(self.settings, "relationship_model", "") or None),
                        temperature=0.0,
                        top_p=0.5,
                        stream=False,
                        enable_thinking=False,
                    )
                    data = _safe_json(response["choices"][0]["message"]["content"])
                    if not isinstance(data, dict):
                        return []
                    return data.get("relationships", []) or []
                except Exception:
                    return None

        batch_results = await asyncio.gather(*[_extract_one(b) for b in batches])

        for batch, raw_rels in zip(batches, batch_results):
            if raw_rels is None:
                errors += 1
                continue
            for raw in raw_rels:
                ok = await self._upsert_relationship(character_id, batch, raw, name_index)
                if ok:
                    upserted += 1

        await self.db.commit()
        return {"chunks": len(chunks), "relationships": upserted, "errors": errors}

    async def _entity_lookup(self, character_id: str) -> dict[UUID, Entity]:
        result = await self.db.execute(
            select(Entity).where(Entity.character_id == UUID(character_id))
        )
        return {e.id: e for e in result.scalars().all()}

    async def _upsert_relationship(
        self,
        character_id: str,
        batch: list[MemoryChunk],
        raw: dict,
        name_index: dict[str, Entity],
    ) -> bool:
        if not isinstance(raw, dict):
            return False
        from_name = (raw.get("from_entity") or "").strip().lower()
        to_name = (raw.get("to_entity") or "").strip().lower()
        if not from_name or not to_name or from_name == to_name:
            return False
        from_entity = name_index.get(from_name)
        to_entity = name_index.get(to_name)
        if from_entity is None or to_entity is None:
            return False
        relation_type = (raw.get("relation_type") or "other").strip().lower()
        strength = int(raw.get("strength") or 50)
        chunk_ids: list[str] = []
        for local_idx in raw.get("evidence_chunk_indices") or []:
            if isinstance(local_idx, int) and 0 <= local_idx < len(batch):
                chunk_ids.append(str(batch[local_idx].id))

        existing = await self.db.execute(
            select(Relationship).where(
                Relationship.character_id == UUID(character_id),
                Relationship.from_entity_id == from_entity.id,
                Relationship.to_entity_id == to_entity.id,
            )
        )
        rel = existing.scalar_one_or_none()
        now = datetime.now(timezone.utc)
        if rel:
            rel.strength = max(rel.strength or 0, strength)
            rel.relation_type = relation_type
            rel.evidence_chunk_ids = list({*(rel.evidence_chunk_ids or []), *chunk_ids})
            rel.last_seen_at = now
        else:
            rel = Relationship(
                character_id=UUID(character_id),
                from_entity_id=from_entity.id,
                to_entity_id=to_entity.id,
                relation_type=relation_type,
                strength=strength,
                evidence_chunk_ids=chunk_ids,
                last_seen_at=now,
                status="active",
            )
            self.db.add(rel)
            await self.db.flush()

        # Mirror to Arango as an associated_with edge so expand_related can
        # find it. Route by entity_type so non-person edges (place↔project,
        # person↔topic, ...) land between the right vertex collections.
        try:
            from_collection = vertex_collection_for_entity(from_entity.entity_type)
            to_collection = vertex_collection_for_entity(to_entity.entity_type)
            self.graph.upsert_edge(
                "associated_with",
                from_id=f"{from_collection}/{from_entity.id}",
                to_id=f"{to_collection}/{to_entity.id}",
                payload={
                    "character_id": str(character_id),
                    "relation_type": relation_type,
                    "strength": rel.strength,
                    "from_entity_type": from_entity.entity_type,
                    "to_entity_type": to_entity.entity_type,
                },
            )
        except Exception:
            # Arango unavailable / vertex not yet upserted — best effort.
            pass
        return True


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
