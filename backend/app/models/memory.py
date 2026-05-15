"""Long-term memory tables — events / preferences / relationships / candidate
memories. These layer on top of the existing MemoryChunk / Entity tables and
are populated by the build pipeline (offline) and the promotion pipeline
(online conversation hook).
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.postgres import Base


class MemoryEvent(Base):
    __tablename__ = "memory_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("characters.id"), index=True
    )
    title: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text)
    significance: Mapped[str | None] = mapped_column(Text)
    participants: Mapped[list] = mapped_column(JSONB, default=list)
    source_chunk_ids: Mapped[list] = mapped_column(JSONB, default=list)
    time_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    time_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    salience_score: Mapped[int] = mapped_column(Integer, default=50)
    confidence: Mapped[int] = mapped_column(Integer, default=50)
    embedding_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    arango_vector_key: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserPreference(Base):
    """User-or-character preference (subject distinguishes whose preference it is).

    `subject="user"` = the human user's preference (e.g. "I like X").
    `subject="character"` = the AI character's own preference learned from source
    material (e.g. character-as-葡萄 likes 奶茶).
    """

    __tablename__ = "user_preferences"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("characters.id"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    subject: Mapped[str] = mapped_column(String(16), default="user", index=True)  # user | character
    polarity: Mapped[str] = mapped_column(String(16), default="like", index=True)  # like|dislike|prefer|avoid
    target: Mapped[str] = mapped_column(String(255))
    target_entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("entities.id"))
    strength: Mapped[int] = mapped_column(Integer, default=50)
    evidence_chunk_ids: Mapped[list] = mapped_column(JSONB, default=list)
    embedding_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    arango_vector_key: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Relationship(Base):
    """Edge between two Entity rows — the authoritative relationship store
    (Arango edges are mirrored from this for graph traversal)."""

    __tablename__ = "memory_relationships"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("characters.id"), index=True
    )
    from_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id"), index=True
    )
    to_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id"), index=True
    )
    relation_type: Mapped[str] = mapped_column(String(64), index=True)  # parent / friend / colleague / romantic / mentor / ...
    strength: Mapped[int] = mapped_column(Integer, default=50)
    evidence_chunk_ids: Mapped[list] = mapped_column(JSONB, default=list)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MemorySweepLog(Base):
    """Append-only audit row written by every archive_stale sweep.

    Captures whatever the sweep returned (per-table scanned/archived/avg
    effective_strength) so we can answer: "is the system healthily
    forgetting?" — i.e. archived counts shouldn't be zero forever (data is
    accumulating without ever being archived) and shouldn't be enormous
    every sweep (thresholds are too aggressive). Plot stats over time to
    spot drift.
    """

    __tablename__ = "memory_sweep_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("characters.id"), index=True
    )  # NULL = fleet-wide sweep (admin endpoint), UUID = single character
    triggered_by: Mapped[str] = mapped_column(String(64), default="system_cron", index=True)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class MemoryCandidate(Base):
    """Holding pen for medium-confidence candidate memories from the online
    promotion pipeline. Items with score >= promotion_threshold are promoted
    into MemoryEvent / UserPreference / Relationship; items below the floor
    are dropped; the band in between sits here until they recur and merge."""

    __tablename__ = "memory_candidates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("characters.id"), index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id")
    )
    candidate_type: Mapped[str] = mapped_column(String(32), index=True)  # event | preference | relationship | fact
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    score_breakdown: Mapped[dict] = mapped_column(JSONB, default=dict)
    recurrence_count: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)  # pending | promoted | merged | dropped
    promoted_to_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
