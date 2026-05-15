import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.postgres import Base


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(120))
    avatar_url: Mapped[str | None] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    plan: Mapped[str] = mapped_column(String(32), default="free")
    role: Mapped[str] = mapped_column(String(32), default="user", index=True)
    beta_agreement_version: Mapped[str | None] = mapped_column(String(32))
    beta_agreement_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    characters: Mapped[list["Character"]] = relationship(back_populates="user")


class Character(Base, TimestampMixin):
    __tablename__ = "characters"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    slug: Mapped[str] = mapped_column(String(120), index=True)
    display_name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    relationship_type: Mapped[str | None] = mapped_column(String(64))
    avatar_url: Mapped[str | None] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    visibility: Mapped[str] = mapped_column(String(32), default="private")
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    voice_ref_path: Mapped[str | None] = mapped_column(String(1024))  # disk path
    voice_ref_meta: Mapped[dict] = mapped_column(JSONB, default=dict)  # mime/duration/etc
    response_style: Mapped[str] = mapped_column(String(16), default="auto")  # chat | novel | auto

    user: Mapped[User | None] = relationship(back_populates="characters")
    sources: Mapped[list["CharacterSource"]] = relationship(back_populates="character")


class CharacterSource(Base, TimestampMixin):
    __tablename__ = "character_sources"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    source_type: Mapped[str] = mapped_column(String(64), index=True)
    original_filename: Mapped[str | None] = mapped_column(String(512))
    object_key: Mapped[str | None] = mapped_column(String(1024))
    mime_type: Mapped[str | None] = mapped_column(String(255))
    file_size: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="uploaded", index=True)
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)

    character: Mapped[Character] = relationship(back_populates="sources")


class SourceFragment(Base):
    __tablename__ = "source_fragments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("character_sources.id"))
    fragment_index: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str | None] = mapped_column(String(255))
    speaker_role: Mapped[str | None] = mapped_column(String(32))
    raw_text: Mapped[str | None] = mapped_column(Text)
    clean_text: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MemoryChunk(Base, TimestampMixin):
    __tablename__ = "memory_chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    source_fragment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("source_fragments.id"))
    chunk_type: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str | None] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    arango_vector_key: Mapped[str | None] = mapped_column(String(255))
    embedding_model: Mapped[str | None] = mapped_column(String(255))
    embedding_dim: Mapped[int | None] = mapped_column(Integer)
    embedding_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    salience_score: Mapped[int] = mapped_column(Integer, default=50)
    confidence: Mapped[int] = mapped_column(Integer, default=50)
    emotion_tags: Mapped[list] = mapped_column(JSONB, default=list)
    entity_ids: Mapped[list] = mapped_column(JSONB, default=list)
    evidence_refs: Mapped[list] = mapped_column(JSONB, default=list)
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)


class CharacterPersona(Base):
    __tablename__ = "character_personas"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    layer0_hard_rules: Mapped[list] = mapped_column(JSONB, default=list)
    identity: Mapped[dict] = mapped_column(JSONB, default=dict)
    speaking_style: Mapped[dict] = mapped_column(JSONB, default=dict)
    emotional_patterns: Mapped[dict] = mapped_column(JSONB, default=dict)
    relationship_behavior: Mapped[dict] = mapped_column(JSONB, default=dict)
    markdown_content: Mapped[str] = mapped_column(Text)
    evidence_refs: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CharacterMemory(Base):
    __tablename__ = "character_memories"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    timeline: Mapped[list] = mapped_column(JSONB, default=list)
    key_events: Mapped[list] = mapped_column(JSONB, default=list)
    places: Mapped[list] = mapped_column(JSONB, default=list)
    inside_jokes: Mapped[list] = mapped_column(JSONB, default=list)
    conflict_patterns: Mapped[list] = mapped_column(JSONB, default=list)
    sweet_moments: Mapped[list] = mapped_column(JSONB, default=list)
    markdown_content: Mapped[str] = mapped_column(Text)
    evidence_refs: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CharacterVersion(Base):
    __tablename__ = "character_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    persona_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("character_personas.id"))
    memory_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("character_memories.id"))
    runtime_prompt: Mapped[str] = mapped_column(Text)
    change_summary: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CharacterSticker(Base, TimestampMixin):
    __tablename__ = "character_stickers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    file_path: Mapped[str] = mapped_column(String(1024))  # disk path
    file_hash: Mapped[str] = mapped_column(String(64), index=True)  # sha256 hex, dedupe key
    mime: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int | None] = mapped_column(Integer)
    short_name: Mapped[str] = mapped_column(String(32), index=True)  # LLM-facing slug, e.g. "无奈"
    caption: Mapped[str | None] = mapped_column(String(255))
    emotion_tags: Mapped[list] = mapped_column(JSONB, default=list)
    source: Mapped[str] = mapped_column(String(16), default="manual", index=True)  # manual | auto
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)


class Conversation(Base, TimestampMixin):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # Legacy 1:1 anchor — for `mode='group'` this is just the "creator" character
    # for back-compat (avatar fallback, list filter); real participants live in
    # conversation_participants.
    character_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("characters.id"), index=True)
    title: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    summary: Mapped[str | None] = mapped_column(Text)
    summary_until_message_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Structured rolling summary — current_topic / mentioned_entities[] /
    # unresolved_intents[] / emotions[]. Used by the slot-based prompt builder
    # so we don't have to reparse the free-form `summary` text every turn.
    summary_struct: Mapped[dict] = mapped_column(JSONB, default=dict)
    # 'private' (1:1, default) or 'group' (multiple AI participants)
    mode: Mapped[str] = mapped_column(String(16), default="private", index=True)
    topic: Mapped[str | None] = mapped_column(String(200))


class ConversationParticipant(Base):
    __tablename__ = "conversation_participants"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("characters.id", ondelete="CASCADE"), primary_key=True
    )
    # 0 = will only speak when @-mentioned. 100 = will jump in on every turn.
    # 50 = default, weighted by moderator's score per turn.
    talkativeness: Mapped[int] = mapped_column(Integer, default=50)
    # Optional override — if set, this is what other characters / users see in
    # @mentions (e.g. character.display_name="葡萄" but in this group calls her "宝宝").
    display_name: Mapped[str | None] = mapped_column(String(40))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(32))
    # NULL for user/system messages. Set for assistant messages so we know
    # *which* character spoke (essential in group chats; redundant but
    # consistent in 1:1 — equals conversation.character_id).
    character_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    content: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(255))
    retrieval_context: Mapped[dict] = mapped_column(JSONB, default=dict)
    safety_flags: Mapped[list] = mapped_column(JSONB, default=list)
    meta: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
