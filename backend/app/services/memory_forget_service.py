"""Archive long-term memory rows that have decayed below the floor.

Run periodically (or on demand via /build/archive-stale). Walks the four
LTM tables for a character, applies the decay function from
`app.services.forgetting`, and sets `status='archived'` on rows whose
effective strength has fallen below the configured floor.

Archived rows stay in Postgres (audit / restore) and the corresponding
Arango vector documents have their `status` field flipped so vector_search
(which filters status=='active') stops surfacing them.

Per-table strength source:
- MemoryEvent      → salience_score
- UserPreference   → strength
- Relationship     → strength
- Entity           → confidence

Last-seen anchor: rows with NULL last_seen_at are treated as fresh
(decay_factor=1.0) so we never archive on the first run before
chat-recall has had a chance to bump anything.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Entity, MemoryEvent, MemorySweepLog, Relationship, UserPreference
from app.services.arango_graph_service import ArangoGraphService
from app.services.forgetting import (
    DEFAULT_ARCHIVE_FLOOR,
    DEFAULT_HALF_LIFE_DAYS,
    effective_strength,
    should_archive,
)
from app.services.runtime_settings import effective_settings


class MemoryForgetService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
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

    async def archive_stale(
        self,
        character_id: str,
        dry_run: bool = False,
        triggered_by: str = "system_cron",
        write_log: bool = True,
    ) -> dict:
        """Archive (or just count, with dry_run=True) every active LTM row
        whose effective_strength has fallen below the floor.

        write_log=True (default) records a MemorySweepLog row so admins
        can see the sweep happened and inspect health metrics over time.
        Pass False from the fleet-wide admin endpoint, which writes its
        own aggregated log row instead.
        """
        await self._ensure_overrides()
        half_life = float(getattr(self.settings, "forgetting_half_life_days", DEFAULT_HALF_LIFE_DAYS))
        floor = int(getattr(self.settings, "forgetting_archive_floor", DEFAULT_ARCHIVE_FLOOR))
        now = datetime.now(timezone.utc)
        char_uuid = UUID(character_id)

        results = {
            "events": await self._sweep_events(char_uuid, half_life, floor, now, dry_run),
            "preferences": await self._sweep_preferences(char_uuid, half_life, floor, now, dry_run),
            "relationships": await self._sweep_relationships(char_uuid, half_life, floor, now, dry_run),
            "entities": await self._sweep_entities(char_uuid, half_life, floor, now, dry_run),
        }
        results["dry_run"] = dry_run
        results["half_life_days"] = half_life
        results["archive_floor"] = floor

        if write_log:
            self.db.add(
                MemorySweepLog(
                    character_id=char_uuid,
                    triggered_by=triggered_by,
                    dry_run=dry_run,
                    stats=results,
                )
            )

        if not dry_run or write_log:
            await self.db.commit()
        return results

    @staticmethod
    def _avg(values: list[int]) -> int | None:
        clean = [v for v in values if v is not None]
        return int(round(sum(clean) / len(clean))) if clean else None

    async def _sweep_events(self, character_id, half_life, floor, now, dry_run):
        result = await self.db.execute(
            select(MemoryEvent).where(
                MemoryEvent.character_id == character_id,
                MemoryEvent.status == "active",
            )
        )
        rows = list(result.scalars().all())
        archived_ids: list[str] = []
        archived_eff: list[int] = []
        kept_eff: list[int] = []
        for row in rows:
            eff = effective_strength(
                row.salience_score, row.last_seen_at,
                half_life_days=half_life, now=now,
            )
            if eff < floor:
                archived_ids.append(str(row.id))
                archived_eff.append(eff)
                if not dry_run:
                    row.status = "archived"
                    self._archive_arango(row.arango_vector_key, "memory_events_vectors")
            else:
                kept_eff.append(eff)
        return {
            "scanned": len(rows),
            "archived": len(archived_ids),
            "ids": archived_ids[:20],
            "avg_effective_strength_active": self._avg(kept_eff),
            "avg_effective_strength_archived": self._avg(archived_eff),
        }

    async def _sweep_preferences(self, character_id, half_life, floor, now, dry_run):
        result = await self.db.execute(
            select(UserPreference).where(
                UserPreference.character_id == character_id,
                UserPreference.status == "active",
            )
        )
        rows = list(result.scalars().all())
        archived_ids: list[str] = []
        archived_eff: list[int] = []
        kept_eff: list[int] = []
        for row in rows:
            eff = effective_strength(
                row.strength, row.last_seen_at,
                half_life_days=half_life, now=now,
            )
            if eff < floor:
                archived_ids.append(str(row.id))
                archived_eff.append(eff)
                if not dry_run:
                    row.status = "archived"
                    self._archive_arango(row.arango_vector_key, "preferences_vectors")
            else:
                kept_eff.append(eff)
        return {
            "scanned": len(rows),
            "archived": len(archived_ids),
            "ids": archived_ids[:20],
            "avg_effective_strength_active": self._avg(kept_eff),
            "avg_effective_strength_archived": self._avg(archived_eff),
        }

    async def _sweep_relationships(self, character_id, half_life, floor, now, dry_run):
        result = await self.db.execute(
            select(Relationship).where(
                Relationship.character_id == character_id,
                Relationship.status == "active",
            )
        )
        rows = list(result.scalars().all())
        archived_ids: list[str] = []
        archived_eff: list[int] = []
        kept_eff: list[int] = []
        for row in rows:
            # Relationships don't have an Arango vector counterpart (they're
            # mirrored as edges, not vector docs), so skip the graph flip.
            eff = effective_strength(
                row.strength, row.last_seen_at,
                half_life_days=half_life, now=now,
            )
            if eff < floor:
                archived_ids.append(str(row.id))
                archived_eff.append(eff)
                if not dry_run:
                    row.status = "archived"
            else:
                kept_eff.append(eff)
        return {
            "scanned": len(rows),
            "archived": len(archived_ids),
            "ids": archived_ids[:20],
            "avg_effective_strength_active": self._avg(kept_eff),
            "avg_effective_strength_archived": self._avg(archived_eff),
        }

    async def _sweep_entities(self, character_id, half_life, floor, now, dry_run):
        result = await self.db.execute(
            select(Entity).where(Entity.character_id == character_id)
        )
        rows = list(result.scalars().all())
        archived_ids: list[str] = []
        archived_eff: list[int] = []
        kept_eff: list[int] = []
        for row in rows:
            # Entity doesn't have a `status` column today — adding one would
            # cascade across many places. Use embedding_status='archived' as
            # the marker so vector_search filters it out (it filters on
            # status=='active' inside Arango, mirroring that flag).
            eff = effective_strength(
                row.confidence, row.last_seen_at,
                half_life_days=half_life, now=now,
            )
            if eff < floor:
                archived_ids.append(str(row.id))
                archived_eff.append(eff)
                if not dry_run:
                    row.embedding_status = "archived"
                    self._archive_arango(row.arango_vector_key, "entities_vectors")
            else:
                kept_eff.append(eff)
        return {
            "scanned": len(rows),
            "archived": len(archived_ids),
            "ids": archived_ids[:20],
            "avg_effective_strength_active": self._avg(kept_eff),
            "avg_effective_strength_archived": self._avg(archived_eff),
        }

    def _archive_arango(self, vector_key: str | None, collection: str) -> None:
        """Flip Arango doc.status to 'archived' so it stops being recalled.
        Best-effort: if Arango is unreachable, the Postgres archive flag
        alone is enough — vector search won't return Postgres-archived rows
        anyway because we always join through Postgres for content."""
        if not vector_key:
            return
        try:
            self.graph.db.collection(collection).update(
                {"_key": str(vector_key), "status": "archived"}
            )
        except Exception:
            return

    async def preview_decay(self, character_id: str, sample: int = 10) -> dict:
        """Diagnostic helper for admins — show a few representative
        effective_strength values without changing anything. Useful for
        tuning forgetting_half_life_days before flipping the live floor."""
        await self._ensure_overrides()
        half_life = float(getattr(self.settings, "forgetting_half_life_days", DEFAULT_HALF_LIFE_DAYS))
        char_uuid = UUID(character_id)

        async def _sample(model, score_field: str):
            result = await self.db.execute(
                select(model).where(model.character_id == char_uuid).limit(sample)
            )
            rows = result.scalars().all()
            return [
                {
                    "id": str(r.id),
                    "raw": getattr(r, score_field),
                    "last_seen_at": r.last_seen_at.isoformat() if r.last_seen_at else None,
                    "effective": effective_strength(
                        getattr(r, score_field), r.last_seen_at,
                        half_life_days=half_life,
                    ),
                }
                for r in rows
            ]

        return {
            "events": await _sample(MemoryEvent, "salience_score"),
            "preferences": await _sample(UserPreference, "strength"),
            "relationships": await _sample(Relationship, "strength"),
            "entities": await _sample(Entity, "confidence"),
            "half_life_days": half_life,
        }
