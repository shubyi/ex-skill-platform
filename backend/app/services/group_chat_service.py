"""Group chat orchestration: multiple AI characters in one conversation.

Architecture:
- The user sends a message.
- A "moderator" LLM call decides which character(s) want to speak (parsing
  @mentions first, falling back to a relevance + talkativeness scoring pass).
- Each chosen character generates their own reply with their own persona,
  memory, RAG retrieval, and stickers — they only see the *visible* group
  history, not each other's private memory.
- After each character speaks, the moderator gets one more chance to pick
  a follow-up speaker (cap: max ~5 AI turns per user message) so the
  group can have natural cross-character ping-pong.

Streamed as SSE with `speaker` boundary events so the frontend can render
each segment under its own avatar/name.
"""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import AsyncIterator

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    Character,
    Conversation,
    ConversationParticipant,
    Message,
)
from app.schemas.api import ChatMessageCreate
from app.services.audit_service import AuditService
from app.services.billing_service import BillingService
from app.services.chat_service import ChatService
from app.services.moderation_service import ModerationService
from app.services import sticker_service


# Hard caps to keep group chat feeling like a chat, not a forum.
MAX_AI_TURNS_PER_USER_MSG = 5
MAX_SPEAKERS_PER_ROUND = 3
MIN_SCORE_TO_SPEAK = 50  # below this, character stays quiet


class GroupChatService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
        self.chat = ChatService(db)

    # ─────────────── Group creation / membership ───────────────

    async def create_group(
        self,
        *,
        user,
        character_ids: list[str],
        topic: str | None,
        title: str | None,
        talkativeness: dict[str, int] | None = None,
    ) -> dict:
        if not character_ids or len(character_ids) < 2:
            raise ValueError("a group needs at least 2 characters")
        if len(character_ids) > 6:
            raise ValueError("group capacity is 6 characters max")

        owned = await self._verify_owns_all(user, character_ids)
        primary = owned[0]  # back-compat anchor for conversation.character_id

        conv = Conversation(
            user_id=user.id,
            character_id=primary.id,
            title=(title or topic or "群聊").strip()[:200],
            status="active",
            mode="group",
            topic=(topic or "").strip()[:200] or None,
        )
        self.db.add(conv)
        await self.db.flush()

        for ch in owned:
            self.db.add(
                ConversationParticipant(
                    conversation_id=conv.id,
                    character_id=ch.id,
                    talkativeness=int((talkativeness or {}).get(str(ch.id), 50)),
                )
            )
        await self.db.commit()
        return {
            "id": str(conv.id),
            "title": conv.title,
            "topic": conv.topic,
            "mode": conv.mode,
            "participants": [
                {
                    "character_id": str(ch.id),
                    "display_name": ch.display_name,
                    "avatar_url": ch.avatar_url,
                    "talkativeness": int((talkativeness or {}).get(str(ch.id), 50)),
                }
                for ch in owned
            ],
        }

    async def list_participants(self, conversation_id: str) -> list[dict]:
        q = await self.db.execute(
            select(ConversationParticipant, Character)
            .join(Character, Character.id == ConversationParticipant.character_id)
            .where(ConversationParticipant.conversation_id == uuid.UUID(conversation_id))
            .order_by(ConversationParticipant.joined_at.asc())
        )
        return [
            {
                "character_id": str(p.character_id),
                "display_name": (p.display_name or c.display_name),
                "avatar_url": c.avatar_url,
                "talkativeness": p.talkativeness,
                "joined_at": p.joined_at.isoformat() if p.joined_at else None,
            }
            for p, c in q.all()
        ]

    async def add_participant(
        self, conversation_id: str, character_id: str, talkativeness: int = 50
    ) -> dict:
        existing = await self.db.execute(
            select(ConversationParticipant).where(
                ConversationParticipant.conversation_id == uuid.UUID(conversation_id),
                ConversationParticipant.character_id == uuid.UUID(character_id),
            )
        )
        if existing.scalar_one_or_none() is not None:
            return {"ok": True, "already": True}
        self.db.add(
            ConversationParticipant(
                conversation_id=uuid.UUID(conversation_id),
                character_id=uuid.UUID(character_id),
                talkativeness=max(0, min(100, talkativeness)),
            )
        )
        await self.db.commit()
        return {"ok": True}

    async def remove_participant(self, conversation_id: str, character_id: str) -> dict:
        from sqlalchemy import delete

        await self.db.execute(
            delete(ConversationParticipant).where(
                ConversationParticipant.conversation_id == uuid.UUID(conversation_id),
                ConversationParticipant.character_id == uuid.UUID(character_id),
            )
        )
        await self.db.commit()
        return {"ok": True}

    async def update_participant_talkativeness(
        self, conversation_id: str, character_id: str, talkativeness: int
    ) -> dict:
        q = await self.db.execute(
            select(ConversationParticipant).where(
                ConversationParticipant.conversation_id == uuid.UUID(conversation_id),
                ConversationParticipant.character_id == uuid.UUID(character_id),
            )
        )
        p = q.scalar_one_or_none()
        if not p:
            return {"ok": False, "reason": "not_a_participant"}
        p.talkativeness = max(0, min(100, talkativeness))
        await self.db.commit()
        return {"ok": True, "talkativeness": p.talkativeness}

    # ─────────────── Speaker selection ───────────────

    @staticmethod
    def _parse_mentions(text: str, name_to_id: dict[str, str]) -> list[str]:
        """Extract @-mentioned character names from a user message and map to
        character_ids. Supports `@葡萄`, `@葡萄 ` and bare `葡萄,`/`葡萄、` patterns
        when the name appears as a clear addressee at the start or end."""
        if not text or not name_to_id:
            return []
        out: list[str] = []
        seen: set[str] = set()
        # 1) Explicit @name (CJK + Latin + digits)
        for m in re.finditer(r"@([一-鿿A-Za-z0-9_]{1,40})", text):
            name = m.group(1)
            cid = name_to_id.get(name)
            if cid and cid not in seen:
                out.append(cid)
                seen.add(cid)
        # 2) Bare-name addressee at the start of message ("葡萄, 你..." / "葡萄: 你...")
        leading = text.lstrip()
        for name, cid in name_to_id.items():
            if cid in seen:
                continue
            if leading.startswith(name) and len(leading) > len(name):
                next_ch = leading[len(name)]
                if next_ch in {",", "，", "、", ":", "：", " ", "\t"}:
                    out.append(cid)
                    seen.add(cid)
        return out

    async def _select_speakers_via_llm(
        self,
        *,
        conversation_id: str,
        user_message: str,
        participants: list[dict],
        recent_text: str,
        already_spoken_this_round: set[str],
    ) -> list[dict]:
        """Ask the chat LLM (same model as replies) to score who wants to talk.
        Returns ordered [{character_id, score, reason}, ...] for speakers
        scoring above the threshold, capped at MAX_SPEAKERS_PER_ROUND."""
        roster_lines = []
        for p in participants:
            if p["character_id"] in already_spoken_this_round:
                continue
            persona = (p.get("persona_summary") or "").strip()
            roster_lines.append(
                f"- 名字: {p['display_name']}（character_id={p['character_id']}）\n"
                f"  人设要点: {persona[:300] or '（暂无）'}\n"
                f"  Talkativeness: {p['talkativeness']}/100"
            )
        if not roster_lines:
            return []

        system = f"""
你是一个群聊调度器。请根据【最近对话】和【刚刚的发言】，决定群里哪些角色现在想/会发言。

判断规则：
1. 跟话题/情绪/角色关系最强的人 → 高分
2. Talkativeness 越高，越倾向于插嘴（即使话题不直接相关）
3. 已经在最近一轮说过话的人 → 减分（除非话题强烈指向）
4. 不要选所有人，只选真正会主动开口的（一般 1-3 个）
5. 如果谁都不会有反应，输出空数组

输出严格 JSON：
{{"speakers":[{{"character_id":"<uuid>","score":0-100,"reason":"<一句话原因>"}}]}}
按 score 倒序，最多 {MAX_SPEAKERS_PER_ROUND} 个。
""".strip()

        roster = "\n".join(roster_lines)
        user_block = f"""
[群成员]
{roster}

[最近对话]
{recent_text or '（无）'}

[当前需要决定谁回应这条]
{user_message}
""".strip()

        provider, model = self.chat._pick_provider([])
        try:
            text, _ = await self.chat.call_chat(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_block},
                ],
                provider,
                model,
            )
        except Exception:
            return []
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except Exception:
            return []
        speakers = data.get("speakers") or []
        valid_ids = {p["character_id"] for p in participants}
        cleaned: list[dict] = []
        for s in speakers:
            cid = (s.get("character_id") or "").strip()
            if cid not in valid_ids:
                continue
            if cid in already_spoken_this_round:
                continue
            score = int(s.get("score") or 0)
            if score < MIN_SCORE_TO_SPEAK:
                continue
            cleaned.append({"character_id": cid, "score": score, "reason": s.get("reason")})
            if len(cleaned) >= MAX_SPEAKERS_PER_ROUND:
                break
        return cleaned

    # ─────────────── Reply generation ───────────────

    async def stream_group_reply(
        self,
        *,
        conversation_id: str,
        payload: ChatMessageCreate,
        user,
    ) -> AsyncIterator[str]:
        """Main SSE entry point. Yields:
            event: meta\n
            event: speaker\n  (one per character that speaks)
            event: delta\n
            event: bubble_done\n
            event: done\n
        """
        await self.chat._ensure_overrides()
        conv = await self.db.get(Conversation, uuid.UUID(conversation_id))
        if conv is None or conv.mode != "group":
            yield self._sse("error", {"message": "not a group conversation"})
            return
        if conv.user_id and user and conv.user_id != user.id:
            yield self._sse("error", {"message": "not your conversation"})
            return

        participants = await self._load_participants_with_persona(conversation_id)
        if len(participants) < 2:
            yield self._sse("error", {"message": "group needs >=2 participants"})
            return

        # 1) Persist user message
        content = (payload.content or "").strip()
        if not content:
            yield self._sse("error", {"message": "empty message"})
            return

        moderation = ModerationService(self.db)
        user_scan = await moderation.scan_message(
            content, user_id=user.id if user else None, character_id=conv.character_id
        )
        user_message = Message(
            conversation_id=conv.id,
            role="user",
            character_id=None,
            content=content,
            safety_flags=[{"actor": "user", **f} for f in user_scan["findings"]],
            meta={},
        )
        self.db.add(user_message)
        await self.db.flush()
        await self.db.commit()

        yield self._sse(
            "meta",
            {
                "conversation_id": conversation_id,
                "user_message_id": str(user_message.id),
                "participants": [
                    {
                        "character_id": p["character_id"],
                        "display_name": p["display_name"],
                        "avatar_url": p["avatar_url"],
                    }
                    for p in participants
                ],
            },
        )

        # 2) Decide speakers — first via @mentions, then moderator
        name_to_id = {p["display_name"]: p["character_id"] for p in participants}
        forced = self._parse_mentions(content, name_to_id)

        already_spoken: set[str] = set()
        ai_turns_left = MAX_AI_TURNS_PER_USER_MSG

        if forced:
            initial_speakers = [
                {"character_id": cid, "score": 100, "reason": "user-mentioned"}
                for cid in forced
            ]
        else:
            recent_text = await self._render_recent_with_speakers(conversation_id, limit=12)
            initial_speakers = await self._select_speakers_via_llm(
                conversation_id=conversation_id,
                user_message=content,
                participants=participants,
                recent_text=recent_text,
                already_spoken_this_round=already_spoken,
            )
            if not initial_speakers:
                # Fail-safe: pick the highest-talkativeness participant so the
                # group never goes silent on the user.
                top = max(participants, key=lambda p: p["talkativeness"])
                initial_speakers = [
                    {
                        "character_id": top["character_id"],
                        "score": 50,
                        "reason": "fallback (highest talkativeness)",
                    }
                ]

        queue: list[dict] = list(initial_speakers)

        # 3) Speak in order; after each, give the moderator a chance to slot in
        # a follow-up speaker (capped) so characters can react to each other.
        while queue and ai_turns_left > 0:
            spk = queue.pop(0)
            ai_turns_left -= 1
            cid = spk["character_id"]
            participant = next(p for p in participants if p["character_id"] == cid)

            async for chunk in self._stream_one_character_turn(
                conversation=conv,
                participant=participant,
                participants=participants,
                user_obj=user,
            ):
                yield chunk

            already_spoken.add(cid)

            if not queue and ai_turns_left > 0:
                # Try one moderator-driven follow-up: did anyone *react* to
                # what was just said?
                recent_text = await self._render_recent_with_speakers(conversation_id, limit=12)
                followups = await self._select_speakers_via_llm(
                    conversation_id=conversation_id,
                    user_message=f"（接续 {participant['display_name']} 刚才的发言，看看有没有人想接话）",
                    participants=participants,
                    recent_text=recent_text,
                    already_spoken_this_round=already_spoken,
                )
                # Be more conservative on follow-ups — only take score>=65
                # (less than initial 50 threshold) so we don't loop forever.
                followups = [s for s in followups if s["score"] >= 65][:1]
                queue.extend(followups)

        yield self._sse("done", {"conversation_id": conversation_id})

    async def _stream_one_character_turn(
        self,
        *,
        conversation: Conversation,
        participant: dict,
        participants: list[dict],
        user_obj,
    ) -> AsyncIterator[str]:
        """Generate ONE character's reply within a group chat. Streams its
        deltas, then `bubble_done` with its message_id + stickers."""
        cid = participant["character_id"]
        conversation_id = str(conversation.id)

        if user_obj is not None:
            await BillingService(self.db).consume(
                user_id=user_obj.id,
                action="chat_reply",
                credits=self.settings.chat_credits_per_message,
                character_id=uuid.UUID(cid),
                reason="group chat reply",
            )

        # The character only "knows" their own persona/memory, but sees all
        # group history (with speaker labels).
        runtime_prompt = await self.chat.get_runtime_prompt(cid)
        corrections = await self.chat._load_corrections(cid)
        recent = await self._load_group_recent_for_prompt(conversation_id)
        style = await self.chat._resolve_response_style(cid)
        sticker_block = sticker_service.render_sticker_block(
            await sticker_service.stickers_for_prompt(self.db, uuid.UUID(cid))
        )

        # Build retrieval against the latest user message
        latest_user_text = next(
            (r["content"] for r in reversed(recent) if r["role"] == "user"),
            "",
        )
        retrieval_context = await self.chat.retrieve_context(cid, latest_user_text or "")

        # Group-specific system header — replaces 1:1 introduction.
        others_lines = [
            f"- {p['display_name']}（{(p.get('relationship_type') or '同伴')}）"
            for p in participants
            if p["character_id"] != cid
        ]
        group_header = f"""
[群聊场景]
你是 **{participant['display_name']}**。当前与你处于同一群聊的还有：
{chr(10).join(others_lines)}

[群聊行为规则]
- 只以"{participant['display_name']}"自己的身份发言，**绝不替别人说话**
- 称呼别人时直接用名字（"莉莉，你..."）；想精准 @ 时写 "@名字"
- 你**只**了解自己的 persona / 记忆。其他人的私密事你不知道；他们说了什么你才知道
- 阅读 [Recent Conversation] 时注意每条前的说话人标签
- 只在你**真的有话想说**时才发言；如果别人正在跟其他人对话且与你无关，可以保持安静
- 严格按 [回复风格] 的多气泡分隔规则
""".strip()

        # Reuse build_messages but inject the group header into runtime_prompt
        runtime_with_group = f"{group_header}\n\n{runtime_prompt or ''}".strip()
        provider, model = self.chat._pick_provider([])

        # Build messages: last visible message becomes the "user_content" to react to,
        # and all prior messages go into recent context.
        if recent:
            target = recent[-1]
            target_speaker = target.get("speaker") or "用户"
            user_content_for_llm = (
                f"（来自 {target_speaker} 的最新一条 / 你需要在群里自然回应这条）\n"
                f"{target.get('content', '')}"
            )
            history = recent[:-1]
        else:
            user_content_for_llm = ""
            history = []

        messages = self.chat.build_messages(
            user_content=user_content_for_llm,
            retrieval_context=retrieval_context,
            runtime_prompt=runtime_with_group,
            corrections=corrections,
            recent=history,
            summary=None,
            response_style=style,
            sticker_block=sticker_block,
        )

        # Tell the frontend a new speaker is starting BEFORE we open the LLM stream.
        yield self._sse(
            "speaker",
            {
                "character_id": cid,
                "display_name": participant["display_name"],
                "avatar_url": participant["avatar_url"],
            },
        )

        # Stream
        from app.services.llm_providers import get_registry

        try:
            llm = get_registry().get(provider)
        except Exception as e:
            yield self._sse("error", {"message": f"provider error: {e}"})
            return

        accumulated = []
        try:
            async for piece in llm.chat_completion_stream(messages, model=model):
                if piece:
                    accumulated.append(piece)
                    yield self._sse("delta", {"content": piece})
        except Exception as e:
            yield self._sse("error", {"message": f"stream error: {e}"})

        full_text = "".join(accumulated).strip()
        if not full_text:
            full_text = "…"

        sticker_meta = await self.chat._resolve_and_bump_stickers(
            character_id=cid, text=full_text
        )

        msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            character_id=uuid.UUID(cid),
            content=full_text,
            model=model,
            retrieval_context=retrieval_context,
            safety_flags=[],
            meta={"stickers": sticker_meta} if sticker_meta else {},
        )
        self.db.add(msg)
        await self.db.flush()
        await self.db.commit()

        yield self._sse(
            "bubble_done",
            {
                "message_id": str(msg.id),
                "character_id": cid,
                "display_name": participant["display_name"],
                "avatar_url": participant["avatar_url"],
                "stickers": sticker_meta,
            },
        )

        await AuditService(self.db).log(
            action="chat.group_message",
            user_id=user_obj.id if user_obj else None,
            character_id=uuid.UUID(cid),
            meta={"conversation_id": conversation_id, "message_id": str(msg.id)},
        )

    # ─────────────── Helpers ───────────────

    async def _verify_owns_all(self, user, character_ids: list[str]) -> list[Character]:
        out: list[Character] = []
        for cid in character_ids:
            ch = await self.db.get(Character, uuid.UUID(cid))
            if ch is None:
                raise ValueError(f"character {cid} not found")
            if ch.user_id and user and ch.user_id != user.id and getattr(user, "role", "") != "admin":
                raise ValueError(f"not your character: {cid}")
            out.append(ch)
        return out

    async def _load_participants_with_persona(self, conversation_id: str) -> list[dict]:
        q = await self.db.execute(
            select(ConversationParticipant, Character)
            .join(Character, Character.id == ConversationParticipant.character_id)
            .where(ConversationParticipant.conversation_id == uuid.UUID(conversation_id))
            .order_by(ConversationParticipant.joined_at.asc())
        )
        rows = q.all()
        out: list[dict] = []
        for p, c in rows:
            persona_md = await self.chat.get_runtime_prompt(str(c.id))
            # Take a one-paragraph summary for the moderator
            persona_summary = (persona_md or "").split("\n\n")[0][:600]
            out.append(
                {
                    "character_id": str(c.id),
                    "display_name": (p.display_name or c.display_name),
                    "avatar_url": c.avatar_url,
                    "relationship_type": c.relationship_type,
                    "talkativeness": p.talkativeness,
                    "persona_summary": persona_summary,
                }
            )
        return out

    async def _render_recent_with_speakers(self, conversation_id: str, limit: int = 12) -> str:
        """Plain-text recent history for the moderator prompt — each line
        prefixed with the speaker's name so it can reason about who's been
        talking to whom."""
        rows = await self._load_group_recent_for_prompt(conversation_id, limit=limit)
        out = []
        for r in rows:
            speaker = r.get("speaker") or ("用户" if r["role"] == "user" else "AI")
            out.append(f"{speaker}: {r['content']}")
        return "\n".join(out)

    async def _load_group_recent_for_prompt(
        self, conversation_id: str, limit: int = 20
    ) -> list[dict]:
        """Load recent messages and resolve each assistant's character → speaker
        name. Returns dicts shaped like ChatService.build_messages expects, but
        with an added `speaker` field used for prompt rendering."""
        # Map character_id → display_name (group-scoped overrides allowed)
        part_q = await self.db.execute(
            select(ConversationParticipant, Character)
            .join(Character, Character.id == ConversationParticipant.character_id)
            .where(ConversationParticipant.conversation_id == uuid.UUID(conversation_id))
        )
        name_map: dict[str, str] = {}
        for p, c in part_q.all():
            name_map[str(c.id)] = (p.display_name or c.display_name)

        msgs_q = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(conversation_id))
            .order_by(Message.created_at.asc())
            .limit(limit * 2)
        )
        rows = list(msgs_q.scalars().all())[-limit:]

        out: list[dict] = []
        for m in rows:
            speaker = "用户"
            if m.role == "assistant":
                speaker = name_map.get(str(m.character_id), "AI")
            elif m.role == "system":
                speaker = "系统"
            out.append(
                {
                    "role": m.role,
                    "content": m.content or "",
                    "speaker": speaker,
                }
            )
        return out

    @staticmethod
    def _sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
