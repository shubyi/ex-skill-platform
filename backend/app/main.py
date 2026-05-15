from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

import app.models  # noqa: F401  ensure models registered before create_all
from app.api.routes_admin import router as admin_router
from app.api.routes_auth import router as auth_router
from app.api.routes_billing import router as billing_router
from app.api.routes_bot import router as bot_router
from app.api.routes_characters import router as characters_router
from app.api.routes_chat import router as chat_router
from app.api.routes_corrections import router as corrections_router
from app.api.routes_graph import router as graph_router
from app.api.routes_health import router as health_router
from app.api.routes_events import router as events_router
from app.api.routes_jobs import router as jobs_router
from app.api.routes_memory import router as memory_router
from app.api.routes_preferences import router as preferences_router
from app.api.routes_privacy import router as privacy_router
from app.api.routes_relationships import router as relationships_router
from app.api.routes_stickers import router as stickers_router
from app.core.config import get_settings
from app.db.postgres import create_all, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.services import bot_task_manager

    await create_all()
    async with engine.begin() as conn:
        await conn.execute(
            text("ALTER TABLE characters ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(1024)")
        )
        await conn.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(32) NOT NULL DEFAULT 'user'")
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_users_role ON users (role)")
        )
        await conn.execute(text("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS summary TEXT"))
        await conn.execute(
            text("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS summary_until_message_id UUID")
        )
        await conn.execute(
            text("ALTER TABLE characters ADD COLUMN IF NOT EXISTS voice_ref_path VARCHAR(1024)")
        )
        await conn.execute(
            text(
                "ALTER TABLE characters ADD COLUMN IF NOT EXISTS voice_ref_meta JSONB NOT NULL DEFAULT '{}'::jsonb"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE characters ADD COLUMN IF NOT EXISTS response_style VARCHAR(16) NOT NULL DEFAULT 'auto'"
            )
        )
        await conn.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS beta_agreement_version VARCHAR(32)")
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS beta_agreement_accepted_at TIMESTAMPTZ"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_conversations_status ON conversations (status)")
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_character_stickers_char ON character_stickers (character_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_character_stickers_hash ON character_stickers (file_hash)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS system_settings (
                    key VARCHAR(128) PRIMARY KEY,
                    value JSONB NOT NULL,
                    updated_by UUID,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        # Group chat: multi-character conversations
        await conn.execute(
            text(
                "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS mode VARCHAR(16) NOT NULL DEFAULT 'private'"
            )
        )
        await conn.execute(
            text("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS topic VARCHAR(200)")
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_conversations_mode ON conversations (mode)")
        )
        await conn.execute(
            text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS character_id UUID")
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_messages_character ON messages (character_id)")
        )
        # Hybrid memory: structured rolling summary + entity enrichment.
        await conn.execute(
            text(
                "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS summary_struct JSONB NOT NULL DEFAULT '{}'::jsonb"
            )
        )
        await conn.execute(text("ALTER TABLE entities ADD COLUMN IF NOT EXISTS summary TEXT"))
        await conn.execute(
            text(
                "ALTER TABLE entities ADD COLUMN IF NOT EXISTS embedding_status VARCHAR(32) NOT NULL DEFAULT 'pending'"
            )
        )
        await conn.execute(
            text("ALTER TABLE entities ADD COLUMN IF NOT EXISTS arango_vector_key VARCHAR(255)")
        )
        await conn.execute(
            text("ALTER TABLE entities ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ")
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_entities_embedding_status ON entities (embedding_status)"
            )
        )
        # Forgetting mechanism — last_seen_at on every LTM table so the archive
        # sweep can decay rows that haven't been recalled in a long time.
        await conn.execute(
            text("ALTER TABLE memory_events ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ")
        )
        await conn.execute(
            text("ALTER TABLE user_preferences ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ")
        )
        # Backfill character_id on legacy assistant messages so 1:1 history
        # renders consistently in any group-aware UI: an assistant message in
        # a private conversation is from that conversation's character.
        await conn.execute(
            text(
                """
                UPDATE messages m
                SET character_id = c.character_id
                FROM conversations c
                WHERE m.conversation_id = c.id
                  AND m.role = 'assistant'
                  AND m.character_id IS NULL
                  AND c.mode = 'private'
                """
            )
        )
    # Start long-poll tasks for any enabled WeChat configs
    await bot_task_manager.start_all()
    try:
        yield
    finally:
        await bot_task_manager.stop_all()


settings = get_settings()
app = FastAPI(title=settings.app_name, lifespan=lifespan)

upload_path = Path(settings.upload_dir)
upload_path.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(upload_path)), name="uploads")

# Private chat uploads dir — must NOT be mounted publicly
Path(settings.chat_upload_dir).mkdir(parents=True, exist_ok=True)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(characters_router, prefix=settings.api_prefix)
app.include_router(corrections_router, prefix=settings.api_prefix)
app.include_router(memory_router, prefix=settings.api_prefix)
app.include_router(events_router, prefix=settings.api_prefix)
app.include_router(preferences_router, prefix=settings.api_prefix)
app.include_router(relationships_router, prefix=settings.api_prefix)
app.include_router(graph_router, prefix=settings.api_prefix)
app.include_router(chat_router, prefix=settings.api_prefix)
app.include_router(jobs_router, prefix=settings.api_prefix)
app.include_router(billing_router, prefix=settings.api_prefix)
app.include_router(privacy_router, prefix=settings.api_prefix)
app.include_router(admin_router, prefix=settings.api_prefix)
app.include_router(bot_router, prefix=settings.api_prefix)
app.include_router(stickers_router, prefix=settings.api_prefix)
