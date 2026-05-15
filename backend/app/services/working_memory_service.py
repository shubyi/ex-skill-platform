"""Working memory — short-lived, per-conversation state in Redis.

What goes here (vs. STM session summary, vs. LTM events):
- `active_topic`        — what the user just brought up (referent for "this"/"那个")
- `active_entities`     — names recently mentioned, used for pronoun resolution
- `pending_questions`   — questions the assistant promised to answer or
                          questions the user asked that aren't resolved yet
- `emotional_state`     — coarse mood tag from the last summary

TTL is short (default 30 min) — if the user steps away for hours and comes
back, we'd rather rebuild from session summary than show stale "current
topic" guesses.

Redis is a hash per conversation_id, so we can update individual fields
without rewriting the whole blob.
"""
from __future__ import annotations

import json
from typing import Any

from app.core.config import get_settings
from app.db.redis import get_redis


WORKING_MEMORY_TTL_SECONDS = 1800  # 30 min — see module docstring for rationale.


class WorkingMemoryService:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.redis = get_redis()

    @staticmethod
    def _key(conversation_id: str) -> str:
        return f"wm:{conversation_id}"

    async def get(self, conversation_id: str) -> dict:
        """Return a flat dict of working-memory fields. Empty dict means
        nothing has been written (or the TTL expired)."""
        try:
            raw = await self.redis.hgetall(self._key(conversation_id))
        except Exception:
            return {}
        if not raw:
            return {}
        out: dict[str, Any] = {}
        for k, v in raw.items():
            # Field values are JSON-encoded so list/dict survive a roundtrip.
            try:
                out[k] = json.loads(v) if v else None
            except (TypeError, ValueError):
                out[k] = v
        return out

    async def update(self, conversation_id: str, **fields: Any) -> None:
        """Merge fields into the hash. Pass None to clear a field. Refreshes
        the TTL on every write so an active conversation keeps its state."""
        if not fields:
            return
        try:
            key = self._key(conversation_id)
            mapping: dict[str, str] = {}
            to_delete: list[str] = []
            for k, v in fields.items():
                if v is None:
                    to_delete.append(k)
                else:
                    mapping[k] = json.dumps(v, ensure_ascii=False)
            if mapping:
                await self.redis.hset(key, mapping=mapping)
            if to_delete:
                await self.redis.hdel(key, *to_delete)
            await self.redis.expire(key, WORKING_MEMORY_TTL_SECONDS)
        except Exception:
            # Working memory is best-effort — never crash a chat over it.
            return

    async def clear(self, conversation_id: str) -> None:
        try:
            await self.redis.delete(self._key(conversation_id))
        except Exception:
            return

    async def update_from_summary(self, conversation_id: str, summary_struct: dict | None) -> None:
        """Convenience: project the structured rolling summary into the
        working-memory fields the prompt builder reads."""
        if not summary_struct:
            return
        await self.update(
            conversation_id,
            active_topic=summary_struct.get("current_topic") or None,
            active_entities=summary_struct.get("mentioned_entities") or None,
            pending_questions=summary_struct.get("unresolved_intents") or None,
            emotional_state=summary_struct.get("emotions") or None,
        )

    async def add_active_entity(self, conversation_id: str, name: str) -> None:
        """Push a name onto active_entities, dedupe and bound length."""
        if not name:
            return
        current = await self.get(conversation_id)
        active = current.get("active_entities") or []
        if not isinstance(active, list):
            active = [active]
        if name in active:
            active.remove(name)
        active.insert(0, name)
        await self.update(conversation_id, active_entities=active[:8])
