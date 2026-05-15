import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.postgres import Base


class BotPlatformConfig(Base):
    """A bot is bound to a single character. Each character can have at most one
    bot per platform; AppID is unique across the whole table so the inbound
    webhook can route by `X-Bot-Appid` header."""

    __tablename__ = "bot_platform_configs"
    __table_args__ = (
        UniqueConstraint("platform", "app_id", name="uq_bot_platform_app_id"),
        UniqueConstraint("platform", "character_id", name="uq_bot_platform_character"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    character_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("characters.id"), index=True
    )
    platform: Mapped[str] = mapped_column(String(64), index=True)
    app_id: Mapped[str] = mapped_column(String(128), index=True)
    app_secret: Mapped[str] = mapped_column(String(255))
    sandbox: Mapped[bool] = mapped_column(default=False)
    enabled: Mapped[bool] = mapped_column(default=True)
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BotBinding(Base):
    """A QQ/wechat user mapped to a platform user *for one specific bot*.
    QQ openid is per-bot, so the same QQ user has different external_ids when
    they DM different character bots — uniqueness is per-config."""

    __tablename__ = "bot_bindings"
    __table_args__ = (
        UniqueConstraint(
            "config_id", "external_id", name="uq_bot_binding_config_external"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    config_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bot_platform_configs.id"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(255), index=True)
    nickname: Mapped[str | None] = mapped_column(String(120))
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BotInviteToken(Base):
    """One-time token a user generates in webapp, types into bot to bind."""

    __tablename__ = "bot_invite_tokens"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bot_platform_configs.id")
    )
    used_external_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
