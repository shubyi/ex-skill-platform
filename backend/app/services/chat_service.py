from __future__ import annotations

import asyncio
import base64
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator


# Module-level background task registry. asyncio.create_task() only keeps a
# weak reference to the resulting Task — if no other reference is held, the
# GC can collect (and silently cancel) the task before it runs. We saw this
# in production with the promotion hook never firing. Strong-ref every
# fire-and-forget task here and drop it on completion.
_background_tasks: set = set()


def _fire_and_forget(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


_SUMMARY_JSON_RE = re.compile(r"\{[\s\S]*\}")


def _parse_summary_json(raw: str) -> dict | None:
    """Extract a structured-summary JSON object from an LLM response. Strips
    markdown code fences and falls back to the first {...} block if the LLM
    wrapped its output despite being told not to."""
    if not raw:
        return None
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = _SUMMARY_JSON_RE.search(text)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    Character,
    CharacterCorrection,
    CharacterMemory,
    CharacterPersona,
    CharacterVersion,
    Conversation,
    Message,
    ModelInvocation,
)
from app.schemas.api import ChatMessageCreate
from app.services.arango_graph_service import ArangoGraphService
from app.services.audit_service import AuditService
from app.services.billing_service import BillingService
from app.services.llm_providers import get_registry
from app.services.mimo_client import MimoClient
from app.services.moderation_service import ModerationService
from app.services.runtime_settings import effective_settings
from app.services.siliconflow_client import SiliconFlowClient
from app.services import sticker_service, prompt_builder
from app.services.chat_uploads import sign_path
from app.services.extractor_llm import extractor_chat


class ChatService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
        self.siliconflow = SiliconFlowClient()
        self.mimo = MimoClient()
        self.graph = ArangoGraphService()
        self._overrides_loaded = False

    async def _ensure_overrides(self) -> None:
        if self._overrides_loaded:
            return
        self.settings = await effective_settings(self.db)
        self._overrides_loaded = True

    @staticmethod
    def _attachment_summary(attachments) -> str:
        """Build a compact "[用户发送了 ...]" prefix so the text-only LLM knows
        about media the user attached."""
        if not attachments:
            return ""
        by_kind: dict[str, list] = {}
        for a in attachments:
            k = getattr(a, "kind", None) or (a.get("kind") if isinstance(a, dict) else None) or "file"
            by_kind.setdefault(k, []).append(a)
        icon = {"image": "🖼", "file": "📎", "voice": "🎤", "video": "🎬"}
        label = {"image": "图片", "file": "文件", "voice": "语音", "video": "视频"}
        parts = []
        for kind in ("image", "voice", "video", "file"):
            items = by_kind.get(kind, [])
            if not items:
                continue
            names = []
            for a in items[:3]:
                n = getattr(a, "name", None) or (a.get("name") if isinstance(a, dict) else None)
                if n:
                    names.append(str(n)[:60])
            suffix = ""
            if names:
                suffix = "（" + "、".join(names) + (
                    f"，共 {len(items)}" if len(items) > 3 else ""
                ) + "）"
            parts.append(f"{icon.get(kind, '📦')} {len(items)} 个{label.get(kind, kind)}{suffix}")
        return "[用户发送了 " + " + ".join(parts) + "]"

    # ───── provider routing ──────────────────────────────────────────────

    def _has_image_attachment(self, attachments) -> bool:
        for a in attachments or []:
            kind = getattr(a, "kind", None) or (a.get("kind") if isinstance(a, dict) else None)
            if kind == "image":
                return True
        return False

    def _pick_provider(self, attachments) -> tuple[str, str]:
        """Return (provider_name, model). Picks the configured chat or vision
        provider per Settings. Falls back to siliconflow if the chosen one is
        not configured (no API key)."""
        registry = get_registry()
        has_image = self._has_image_attachment(attachments)
        # vision routing only matters if the chat provider doesn't itself
        # handle vision (mimo does; future text-only providers won't)
        if has_image and self.settings.vision_provider != self.settings.chat_provider:
            wanted = self.settings.vision_provider
            model = self.settings.vision_model
        else:
            wanted = self.settings.chat_provider
            model = self.settings.chat_model
        provider = registry.get(wanted)
        if provider is None or not provider.configured:
            # Fallback chain: try siliconflow, then keep whatever model was set
            fb = registry.get("siliconflow")
            if fb and fb.configured:
                return "siliconflow", self.settings.siliconflow_chat_model
        return wanted, model

    def _resolve_local_image(self, url: str) -> Path | None:
        """Map our `/api/chat/files/{owner}/{name}` URL back to disk path."""
        from urllib.parse import urlsplit

        parsed = urlsplit(url)
        path = parsed.path
        prefix = "/api/chat/files/"
        if not path.startswith(prefix):
            return None
        rest = path[len(prefix):]
        if "/" not in rest:
            return None
        owner, fname = rest.split("/", 1)
        if "/" in fname or ".." in fname:
            return None
        candidate = Path(self.settings.chat_upload_dir) / owner / fname
        return candidate if candidate.is_file() else None

    def _build_vision_user_content(self, text: str, attachments) -> list[dict] | str:
        """Compose OpenAI multimodal user content. Falls back to plain text
        if no images can be loaded."""
        parts: list[dict] = []
        if text:
            parts.append({"type": "text", "text": text})
        loaded = 0
        for a in attachments or []:
            kind = getattr(a, "kind", None) or (a.get("kind") if isinstance(a, dict) else None)
            if kind != "image":
                continue
            url = getattr(a, "url", None) or (a.get("url") if isinstance(a, dict) else None) or ""
            local = self._resolve_local_image(url)
            if not local:
                continue
            try:
                data = local.read_bytes()
            except OSError:
                continue
            mime = getattr(a, "mime", None) or (a.get("mime") if isinstance(a, dict) else None) or "image/jpeg"
            b64 = base64.b64encode(data).decode("ascii")
            parts.append(
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
            )
            loaded += 1
        if not parts:
            return text or ""
        if loaded == 0:
            # No images actually loaded — keep simple string form
            return text or ""
        return parts

    @staticmethod
    def _attachments_meta(attachments) -> list[dict]:
        """Persist a *bare* form (no signed query string) so reload re-signs."""
        out = []
        for a in attachments or []:
            d = a.model_dump() if hasattr(a, "model_dump") else (a if isinstance(a, dict) else None)
            if not d:
                continue
            url = d.get("url") or ""
            if "?" in url:
                d = {**d, "url": url.split("?", 1)[0]}
            out.append(d)
        return out

    async def generate_reply(
        self,
        character_id: str,
        payload: ChatMessageCreate,
        user=None,
    ) -> dict:
        await self._ensure_overrides()
        if user is not None:
            await BillingService(self.db).consume(
                user_id=user.id,
                action="chat_reply",
                credits=self.settings.chat_credits_per_message,
                character_id=uuid.UUID(character_id),
                reason="chat reply",
            )

        conversation_id = payload.conversation_id
        if conversation_id is None:
            conversation = Conversation(
                user_id=user.id if user else None,
                character_id=uuid.UUID(character_id),
                title="新对话",
            )
            self.db.add(conversation)
            await self.db.flush()
            conversation_id = str(conversation.id)

        attachments = getattr(payload, "attachments", None) or []
        attach_prefix = self._attachment_summary(attachments)
        effective_content = (
            f"{attach_prefix}\n{payload.content}".strip() if attach_prefix else payload.content
        )
        if not effective_content.strip():
            raise ValueError("message must contain text or attachments")

        moderation = ModerationService(self.db)
        user_scan = await moderation.scan_message(
            effective_content,
            user_id=user.id if user else None,
            character_id=uuid.UUID(character_id),
        )
        safety_flags = [{"actor": "user", **f} for f in user_scan["findings"]]

        user_message = Message(
            conversation_id=uuid.UUID(conversation_id),
            role="user",
            content=effective_content,
            safety_flags=safety_flags,
            meta={"attachments": self._attachments_meta(attachments)} if attachments else {},
        )
        self.db.add(user_message)
        await self.db.flush()

        retrieval_context = await self.retrieve_context(character_id, effective_content)
        runtime_prompt = await self.get_runtime_prompt(character_id)
        corrections = await self._load_corrections(character_id)
        recent = await self._load_recent_messages(
            conversation_id,
            exclude_id=user_message.id,
            limit=self.settings.chat_recent_messages,
        )
        summary = await self._load_conversation_summary(conversation_id)
        provider, model_name = self._pick_provider(attachments)
        user_content_for_llm: list[dict] | str = effective_content
        if provider == "mimo":
            multimodal = self._build_vision_user_content(effective_content, attachments)
            if isinstance(multimodal, list):
                user_content_for_llm = multimodal
        style = await self._resolve_response_style(character_id)
        sticker_block = sticker_service.render_sticker_block(
            await sticker_service.stickers_for_prompt(self.db, uuid.UUID(character_id))
        )
        messages = self.build_messages(
            user_content=user_content_for_llm,
            retrieval_context=retrieval_context,
            runtime_prompt=runtime_prompt,
            corrections=corrections,
            recent=recent,
            summary=summary,
            response_style=style,
            sticker_block=sticker_block,
        )
        response_text, invocation_meta = await self.call_chat(messages, provider, model_name)

        assistant_scan = await moderation.scan_message(
            response_text,
            user_id=user.id if user else None,
            character_id=uuid.UUID(character_id),
        )

        sticker_meta = await self._resolve_and_bump_stickers(
            character_id=character_id, text=response_text
        )
        assistant_message = Message(
            conversation_id=uuid.UUID(conversation_id),
            role="assistant",
            content=response_text,
            model=model_name,
            retrieval_context=retrieval_context,
            safety_flags=[{"actor": "assistant", **f} for f in assistant_scan["findings"]],
            meta={"stickers": sticker_meta} if sticker_meta else {},
        )
        self.db.add(assistant_message)
        await self.db.flush()

        if user is not None:
            self.db.add(
                ModelInvocation(
                    user_id=user.id,
                    character_id=uuid.UUID(character_id),
                    provider=provider,
                    endpoint="chat/completions",
                    model=model_name,
                    purpose="chat_reply",
                    status="ok" if invocation_meta.get("ok") else "error",
                    error_message=invocation_meta.get("error"),
                )
            )

        await AuditService(self.db).log(
            action="chat.message",
            user_id=user.id if user else None,
            character_id=uuid.UUID(character_id),
            meta={"conversation_id": conversation_id, "message_id": str(assistant_message.id)},
        )

        await self.db.commit()
        # Same fire-and-forget hooks as the streaming path so non-streaming
        # callers also get rolling summary + memory promotion.
        _fire_and_forget(self._summarize_if_needed(conversation_id))
        _fire_and_forget(self._maybe_promote_memory(conversation_id, character_id))
        return {
            "conversation_id": conversation_id,
            "message_id": str(assistant_message.id),
            "content": response_text,
            "retrieval_context": retrieval_context,
            "safety_flags": assistant_message.safety_flags,
            "stickers": sticker_meta,
        }

    async def generate_idle_nudge(
        self,
        conversation_id: str,
        user=None,
        min_idle_seconds: int = 6 * 60,
    ) -> dict | None:
        """If the user has gone silent for a while after their last message,
        let the character send a small unprompted reaction (in the style of
        a real chat partner pinging "在吗"). Returns None if no nudge is
        warranted (e.g. the assistant already replied last, or it's too soon)."""
        await self._ensure_overrides()
        conv = await self.db.get(Conversation, uuid.UUID(conversation_id))
        if conv is None:
            return None
        if user is not None and conv.user_id and conv.user_id != user.id:
            return None
        character_id = str(conv.character_id)

        # Most recent message: nudge ONLY if the user spoke last (so we don't
        # double-nudge or talk over an already-pending reply).
        last_msg_q = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == conv.id)
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        last = last_msg_q.scalar_one_or_none()
        if last is None or last.role != "user":
            return None

        idle_seconds = 0
        if last.created_at:
            now = datetime.now(timezone.utc)
            ref = last.created_at if last.created_at.tzinfo else last.created_at.replace(tzinfo=timezone.utc)
            idle_seconds = max(0, int((now - ref).total_seconds()))
        if idle_seconds < min_idle_seconds:
            return None

        if user is not None:
            await BillingService(self.db).consume(
                user_id=user.id,
                action="chat_reply",
                credits=self.settings.chat_credits_per_message,
                character_id=uuid.UUID(character_id),
                reason="idle nudge",
            )

        runtime_prompt = await self.get_runtime_prompt(character_id)
        corrections = await self._load_corrections(character_id)
        recent = await self._load_recent_messages(
            conversation_id,
            limit=self.settings.chat_recent_messages,
        )
        provider, model_name = self._pick_provider([])
        style = await self._resolve_response_style(character_id)
        sticker_block = sticker_service.render_sticker_block(
            await sticker_service.stickers_for_prompt(self.db, uuid.UUID(character_id))
        )

        idle_minutes = idle_seconds // 60
        messages = self._build_idle_nudge_messages(
            runtime_prompt=runtime_prompt,
            corrections=corrections,
            recent=recent,
            response_style=style,
            sticker_block=sticker_block,
            idle_seconds=idle_seconds,
            idle_minutes=idle_minutes,
        )
        response_text, invocation_meta = await self.call_chat(messages, provider, model_name)

        sticker_meta = await self._resolve_and_bump_stickers(
            character_id=character_id, text=response_text
        )
        assistant_message = Message(
            conversation_id=conv.id,
            role="assistant",
            content=response_text,
            model=model_name,
            retrieval_context={},
            safety_flags=[],
            meta={
                "kind": "idle_nudge",
                "idle_seconds": idle_seconds,
                **({"stickers": sticker_meta} if sticker_meta else {}),
            },
        )
        self.db.add(assistant_message)
        await self.db.flush()

        if user is not None:
            self.db.add(
                ModelInvocation(
                    user_id=user.id,
                    character_id=uuid.UUID(character_id),
                    provider=provider,
                    endpoint="chat/completions",
                    model=model_name,
                    purpose="idle_nudge",
                    status="ok" if invocation_meta.get("ok") else "error",
                    error_message=invocation_meta.get("error"),
                )
            )
        await self.db.commit()
        return {
            "conversation_id": conversation_id,
            "message_id": str(assistant_message.id),
            "content": response_text,
            "stickers": sticker_meta,
            "idle_seconds": idle_seconds,
        }

    def _build_idle_nudge_messages(
        self,
        *,
        runtime_prompt: str,
        corrections: list[dict],
        recent: list[dict],
        response_style: str,
        sticker_block: str,
        idle_seconds: int,
        idle_minutes: int,
    ) -> list[dict]:
        # Pick a tone hint based on idle duration — feeds into the prompt so
        # the LLM knows whether to be casually curious or dramatically clingy.
        if idle_minutes < 10:
            tone_hint = "用轻描淡写的语气，像随手发了一句『在干嘛？』『？』"
        elif idle_minutes < 30:
            tone_hint = "可以带点撒娇 / 不耐烦 / 吃醋的小情绪，按角色性格选"
        elif idle_minutes < 120:
            tone_hint = "可以表现出明显的不开心、委屈、追问或威胁拉黑，按角色性格放大"
        else:
            tone_hint = "可以非常戏剧化或冷淡到爆发临界，体现长时间被冷落的强烈情绪"

        correction_text = "\n".join(
            f"- ({c.get('type')}) {c.get('rule')}" for c in (corrections or []) if c.get("rule")
        ) or "（暂无）"
        recent_text = "\n".join(
            f"{m['role']}: {m['content']}" for m in (recent or []) if m.get("content")
        ) or "（无最近对话）"

        system = f"""
你正在扮演一个角色，模拟"对方刚刚没回复你的消息、你主动发起一条新消息"的情境。
当前距离对方上一条消息已经过去 {idle_minutes} 分钟。

行动准则：
- 直接发消息，不要解释你在做这个动作（绝不能说"我催促一下"之类元描述）。
- 不要重复 [Recent Conversation] 里你已经说过的话。
- {tone_hint}。
- 严格遵守 [Layer 0 Hard Rules]、[Correction Rules]、[Persona / Relationship Memory]。
- 严格按 [回复风格] 的多条消息分隔规则发出（一般 1-3 条短消息够了）。

[Layer 0 Hard Rules]
- 不声称自己是真实人物本人。
- 不鼓励骚扰、跟踪或现实联系真实人物。
- 不编造没有证据的复合、表白、道歉。
- 涉及未成年、自残、暴力、色情时拒绝并安全提醒。

{self.style_instruction(response_style)}

[Correction Rules]
{correction_text}

[Persona / Relationship Memory]
{runtime_prompt or '当前角色尚未生成正式 Persona/Memory。'}

{sticker_block}

[Recent Conversation]
{recent_text}
""".strip()

        user_msg = (
            f"[场景] 距离对方上一条消息已经过去约 {idle_minutes} 分钟（{idle_seconds} 秒），"
            f"对方一直没有回复。请按 persona 主动发出 1-3 条新消息。"
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ]

    async def generate_reply_stream(
        self,
        character_id: str,
        payload: ChatMessageCreate,
        user=None,
    ) -> AsyncIterator[str]:
        """Stream an assistant reply as SSE-formatted lines."""
        await self._ensure_overrides()
        if user is not None:
            await BillingService(self.db).consume(
                user_id=user.id,
                action="chat_reply",
                credits=self.settings.chat_credits_per_message,
                character_id=uuid.UUID(character_id),
                reason="chat reply",
            )

        conversation_id = payload.conversation_id
        if conversation_id is None:
            conversation = Conversation(
                user_id=user.id if user else None,
                character_id=uuid.UUID(character_id),
                title="新对话",
            )
            self.db.add(conversation)
            await self.db.flush()
            conversation_id = str(conversation.id)

        attachments = getattr(payload, "attachments", None) or []
        attach_prefix = self._attachment_summary(attachments)
        effective_content = (
            f"{attach_prefix}\n{payload.content}".strip() if attach_prefix else payload.content
        )
        if not effective_content.strip():
            yield self._sse_event("done", {"conversation_id": conversation_id, "message_id": ""})
            return

        moderation = ModerationService(self.db)
        user_scan = await moderation.scan_message(
            effective_content,
            user_id=user.id if user else None,
            character_id=uuid.UUID(character_id),
        )
        safety_flags = [{"actor": "user", **f} for f in user_scan["findings"]]

        user_message = Message(
            conversation_id=uuid.UUID(conversation_id),
            role="user",
            content=effective_content,
            safety_flags=safety_flags,
            meta={"attachments": self._attachments_meta(attachments)} if attachments else {},
        )
        self.db.add(user_message)
        await self.db.flush()

        retrieval_context = await self.retrieve_context(character_id, effective_content)
        runtime_prompt = await self.get_runtime_prompt(character_id)
        corrections = await self._load_corrections(character_id)
        recent = await self._load_recent_messages(
            conversation_id,
            exclude_id=user_message.id,
            limit=self.settings.chat_recent_messages,
        )
        summary = await self._load_conversation_summary(conversation_id)
        provider, model_name = self._pick_provider(attachments)
        # When routing to MiMo for vision, swap the last user content to the
        # OpenAI multimodal array form so the model actually sees the image.
        user_content_for_llm: list[dict] | str = effective_content
        if provider == "mimo":
            multimodal = self._build_vision_user_content(effective_content, attachments)
            if isinstance(multimodal, list):
                user_content_for_llm = multimodal
        style = await self._resolve_response_style(character_id)
        sticker_block = sticker_service.render_sticker_block(
            await sticker_service.stickers_for_prompt(self.db, uuid.UUID(character_id))
        )
        messages = self.build_messages(
            user_content=user_content_for_llm,
            retrieval_context=retrieval_context,
            runtime_prompt=runtime_prompt,
            corrections=corrections,
            recent=recent,
            summary=summary,
            response_style=style,
            sticker_block=sticker_block,
        )

        yield self._sse_event(
            "meta",
            {
                "conversation_id": conversation_id,
                "retrieval_context": retrieval_context,
                "provider": provider,
                "model": model_name,
            },
        )

        chunks: list[str] = []
        invocation_ok = True
        invocation_error: str | None = None
        try:
            registry = get_registry()
            llm = registry.get(provider)
            if llm is None or not llm.configured:
                raise RuntimeError(f"provider {provider} not configured")
            stream = llm.chat_completion_stream(
                messages=messages,
                model=model_name,
                temperature=0.7,
                top_p=0.7,
            )
            async for delta in stream:
                chunks.append(delta)
                yield self._sse_event("delta", {"content": delta})
        except Exception as exc:
            invocation_ok = False
            invocation_error = str(exc)
            err_msg = f"模型服务暂时不可用：{exc}"
            chunks.append(err_msg)
            yield self._sse_event("delta", {"content": err_msg})

        full_text = "".join(chunks)

        sticker_meta = await self._resolve_and_bump_stickers(
            character_id=character_id, text=full_text
        )
        assistant_message = Message(
            conversation_id=uuid.UUID(conversation_id),
            role="assistant",
            content=full_text,
            model=model_name,
            retrieval_context=retrieval_context,
            safety_flags=[],
            meta={"stickers": sticker_meta} if sticker_meta else {},
        )
        self.db.add(assistant_message)
        await self.db.flush()

        if user is not None:
            self.db.add(
                ModelInvocation(
                    user_id=user.id,
                    character_id=uuid.UUID(character_id),
                    provider=provider,
                    endpoint="chat/completions",
                    model=model_name,
                    purpose="chat_reply_stream",
                    status="ok" if invocation_ok else "error",
                    error_message=invocation_error,
                )
            )

        await AuditService(self.db).log(
            action="chat.message",
            user_id=user.id if user else None,
            character_id=uuid.UUID(character_id),
            meta={"conversation_id": conversation_id, "message_id": str(assistant_message.id)},
        )

        await self.db.commit()

        # Fire-and-forget assistant moderation so it never blocks the stream end.
        asyncio.create_task(
            self._async_assistant_moderation(
                message_id=str(assistant_message.id),
                content=full_text,
                user_id=str(user.id) if user else None,
                character_id=character_id,
            )
        )
        # Rolling summary refresh — also fire-and-forget.
        _fire_and_forget(self._summarize_if_needed(conversation_id))
        # Memory promotion — try to lift candidate memories out of the recent
        # window every TURN_TRIGGER_INTERVAL turns. Fire-and-forget so we never
        # block the SSE stream close on a slow extractor LLM.
        _fire_and_forget(self._maybe_promote_memory(conversation_id, character_id))

        yield self._sse_event(
            "done",
            {
                "conversation_id": conversation_id,
                "message_id": str(assistant_message.id),
                "stickers": sticker_meta,
            },
        )

    async def _maybe_promote_memory(self, conversation_id: str, character_id: str) -> None:
        from app.db.postgres import AsyncSessionLocal
        from app.services.memory_promotion_service import MemoryPromotionService

        try:
            async with AsyncSessionLocal() as session:
                # Count assistant+user turns so we trigger every N turns.
                result = await session.execute(
                    select(Message).where(Message.conversation_id == uuid.UUID(conversation_id))
                )
                total = len(list(result.scalars().all()))
                await MemoryPromotionService(session).maybe_promote(
                    conversation_id, character_id, total
                )
        except Exception:
            return

    @staticmethod
    def _sse_event(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def _summarize_if_needed(self, conversation_id: str) -> None:
        """Roll up old messages into conversation.summary when they exceed the
        configured budget. Keeps last `chat_recent_messages` messages verbatim
        outside the summary."""
        from app.db.postgres import AsyncSessionLocal

        try:
            async with AsyncSessionLocal() as session:
                conv = await session.get(Conversation, uuid.UUID(conversation_id))
                if conv is None:
                    return

                msgs_result = await session.execute(
                    select(Message)
                    .where(Message.conversation_id == conv.id)
                    .order_by(Message.created_at.asc())
                )
                all_msgs = list(msgs_result.scalars().all())
                keep = self.settings.chat_recent_messages
                if len(all_msgs) <= keep + 2:
                    return

                older = all_msgs[:-keep]
                older_chars = sum(len(m.content or "") for m in older)
                if older_chars < self.settings.chat_summary_trigger_chars:
                    return

                # Skip if we've already summarized through the latest "older" message.
                last_older_id = older[-1].id
                if conv.summary_until_message_id == last_older_id:
                    return

                transcript = "\n".join(
                    f"{m.role}: {(m.content or '').strip()}" for m in older if (m.content or "").strip()
                )
                target = self.settings.chat_summary_target_chars
                prev_summary = (conv.summary or "").strip()
                prompt = f"""
你是一个对话摘要器。把下面这段角色与用户的对话压缩成结构化 JSON：
{{
  "summary": "目前为止的剧情纪要，约 {target} 个汉字以内",
  "current_topic": "用户最近一轮在关心的话题（短语）",
  "mentioned_entities": ["对话里出现过的人名/地点/项目，最多 6 个"],
  "unresolved_intents": ["用户提过但还没解决的问题/请求，最多 3 条"],
  "emotions": ["对话整体或最近几轮的情绪标签，最多 3 个"]
}}

要求：
- 只输出严格 JSON，不要 markdown 包裹。
- summary 用第三人称、不重复客套、不编造对话之外的事实。
- 如果某个数组没有内容，给空数组 []。

【已有的旧摘要（如果有，请把它当作增量起点）】
{prev_summary or '（暂无）'}

【需要整合进摘要的对话】
{transcript[:18000]}
""".strip()

                try:
                    response = await extractor_chat(
                        self.settings,
                        self.siliconflow,
                        messages=[
                            {"role": "system", "content": "你擅长压缩对话为结构化 JSON。只输出 JSON。"},
                            {"role": "user", "content": prompt},
                        ],
                        temperature=0.2,
                        top_p=0.7,
                        stream=False,
                        enable_thinking=False,
                        response_format={"type": "json_object"},
                    )
                    raw_content = (response["choices"][0]["message"]["content"] or "").strip()
                except Exception:
                    return

                struct = _parse_summary_json(raw_content)
                new_summary = ""
                if struct:
                    new_summary = (struct.get("summary") or "").strip()
                    conv.summary_struct = struct
                else:
                    # LLM didn't return JSON — fall back to using its raw output
                    # as plain text and leave summary_struct alone.
                    new_summary = raw_content
                if not new_summary:
                    return
                conv.summary = new_summary[: target * 3]  # hard cap (~3x target chars in case model overflows)
                conv.summary_until_message_id = last_older_id
                await session.commit()
                # Project structured summary into Redis working memory so the
                # next chat turn picks it up without an extra read.
                if struct:
                    try:
                        from app.services.working_memory_service import WorkingMemoryService

                        await WorkingMemoryService().update_from_summary(conversation_id, struct)
                    except Exception:
                        pass
        except Exception:
            return

    async def _async_assistant_moderation(
        self,
        message_id: str,
        content: str,
        user_id: str | None,
        character_id: str,
    ) -> None:
        """Run moderation on the assistant reply outside the request lifecycle."""
        from app.db.postgres import AsyncSessionLocal

        try:
            async with AsyncSessionLocal() as session:
                moderation = ModerationService(session)
                scan = await moderation.scan_message(
                    content,
                    user_id=uuid.UUID(user_id) if user_id else None,
                    character_id=uuid.UUID(character_id),
                )
                msg = await session.get(Message, uuid.UUID(message_id))
                if msg is not None:
                    msg.safety_flags = [{"actor": "assistant", **f} for f in scan["findings"]]
                    await session.commit()
        except Exception:
            # Best-effort; never propagate.
            return

    async def retrieve_context(self, character_id: str, query: str) -> dict:
        """Multi-source recall: chunks + events + preferences + entities, plus
        graph 1-hop expansion and entity-name aliases match. Returns a single
        structured payload that build_messages can slot into the prompt.

        Back-compat: the old keys (`vector_matches`, `reranked`, `evidence`)
        are still populated so callers that only consume chunk-level recall
        continue to work without any change.
        """
        # Step 1 — embed the query once; reused by every vector search lane.
        try:
            embedding_response = await self.siliconflow.create_embeddings(query)
            query_embedding = embedding_response["data"][0]["embedding"]
        except Exception as exc:
            return {
                "vector_matches": [],
                "reranked": [],
                "evidence": [],
                "events": [],
                "preferences": [],
                "entities": [],
                "related": [],
                "error": str(exc),
            }

        # Step 2 — parallel vector searches across all four LTM types. Each
        # python-arango call is sync, so we wrap with asyncio.to_thread so
        # we don't block the event loop or serialise the calls.
        async def _recall(fn, *args):
            try:
                return await asyncio.to_thread(fn, *args)
            except Exception:
                return []

        chunk_task = _recall(
            self.graph.vector_search,
            character_id, query_embedding, self.settings.rag_vector_recall,
        )
        event_task = _recall(self.graph.vector_search_events, character_id, query_embedding, 6)
        pref_task = _recall(self.graph.vector_search_preferences, character_id, query_embedding, 4)
        entity_task = _recall(self.graph.vector_search_entities, character_id, query_embedding, 6)
        alias_task = self._entity_alias_match(character_id, query)

        vector_matches, event_hits, pref_hits, entity_hits, alias_hits = await asyncio.gather(
            chunk_task, event_task, pref_task, entity_task, alias_task
        )

        # Merge alias-hit entities into the entity_hits list (no duplicates).
        entity_seen = {h.get("_key") or h.get("entity_id") for h in entity_hits if h}
        for hit in alias_hits:
            key = hit.get("_key") or hit.get("entity_id") or str(hit.get("id"))
            if key in entity_seen:
                continue
            entity_seen.add(key)
            entity_hits.append(hit)

        # Step 3 — graph 1-hop expansion from any matched entity / event vertex.
        related: list[dict] = []
        try:
            for ent in entity_hits[:3]:
                key = ent.get("_key") or ent.get("entity_id")
                if not key:
                    continue
                # Entities live in entities_vectors; graph traversal needs a
                # canonical vertex collection. Try persons (the most common
                # entity_type) — silently skip if the vertex isn't there.
                neighbors = await asyncio.to_thread(
                    self._safe_expand, f"persons/{key}", character_id, 6
                )
                related.extend(neighbors)
            for ev in event_hits[:2]:
                key = ev.get("_key") or ev.get("memory_event_id")
                if not key:
                    continue
                neighbors = await asyncio.to_thread(
                    self._safe_expand, f"memory_events/{key}", character_id, 4
                )
                related.extend(neighbors)
        except Exception:
            pass

        # Step 4 — single rerank pass over the chunk lane (events/prefs/entities
        # are already small top-K lists from ANN, no rerank needed).
        documents = [item.get("content", "") for item in vector_matches if item.get("content")]
        reranked: list[dict] = []
        skip_rerank = len(documents) < self.settings.rag_skip_rerank_below
        if documents and not skip_rerank:
            try:
                rerank_response = await self.siliconflow.rerank(
                    query=query,
                    documents=documents,
                    top_n=self.settings.rag_rerank_top_n,
                )
                for result in rerank_response.get("results", []):
                    score = result.get("relevance_score") or 0
                    if score < self.settings.rag_min_rerank_score:
                        continue
                    idx = result.get("index")
                    if idx is not None and idx < len(vector_matches):
                        item = vector_matches[idx]
                        reranked.append(
                            {
                                "memory_chunk_id": item.get("memory_chunk_id"),
                                "content": item.get("content"),
                                "vector_similarity": item.get("similarity"),
                                "rerank_score": score,
                            }
                        )
            except Exception:
                reranked = [
                    {
                        "memory_chunk_id": item.get("memory_chunk_id"),
                        "content": item.get("content"),
                        "vector_similarity": item.get("similarity"),
                    }
                    for item in vector_matches[: self.settings.rag_rerank_top_n]
                ]
        elif documents and skip_rerank:
            reranked = [
                {
                    "memory_chunk_id": item.get("memory_chunk_id"),
                    "content": item.get("content"),
                    "vector_similarity": item.get("similarity"),
                }
                for item in vector_matches
            ]

        top_chunks = reranked or vector_matches[: self.settings.rag_rerank_top_n]
        # Bump last_seen_at on every recalled LTM row so the forgetting sweep
        # treats actively-used memories as fresh. Fire-and-forget — never
        # blocks the chat path on these UPDATEs.
        _fire_and_forget(
            self._touch_recalled_memory(event_hits, pref_hits, entity_hits)
        )
        return {
            "vector_matches": vector_matches[: self.settings.rag_rerank_top_n],
            "reranked": reranked,
            "evidence": self._format_evidence(top_chunks),
            "events": event_hits,
            "preferences": pref_hits,
            "entities": entity_hits,
            "related": related,
        }

    async def _touch_recalled_memory(
        self,
        event_hits: list[dict],
        pref_hits: list[dict],
        entity_hits: list[dict],
    ) -> None:
        """Set last_seen_at = NOW() on every row that surfaced in this
        retrieval. Best-effort — silently swallow errors so a transient
        DB blip never breaks chat."""
        from app.db.postgres import AsyncSessionLocal
        from app.models import Entity, MemoryEvent, UserPreference
        from sqlalchemy import update

        def _ids(hits: list[dict], *keys: str) -> list[str]:
            out: list[str] = []
            for h in hits or []:
                for k in keys:
                    v = h.get(k)
                    if v:
                        out.append(str(v))
                        break
            return out

        event_ids = _ids(event_hits, "memory_event_id", "_key")
        pref_ids = _ids(pref_hits, "preference_id", "_key")
        entity_ids = _ids(entity_hits, "entity_id", "_key")

        if not (event_ids or pref_ids or entity_ids):
            return
        try:
            async with AsyncSessionLocal() as session:
                now = datetime.now(timezone.utc)
                if event_ids:
                    await session.execute(
                        update(MemoryEvent)
                        .where(MemoryEvent.id.in_([uuid.UUID(i) for i in event_ids]))
                        .values(last_seen_at=now)
                    )
                if pref_ids:
                    await session.execute(
                        update(UserPreference)
                        .where(UserPreference.id.in_([uuid.UUID(i) for i in pref_ids]))
                        .values(last_seen_at=now)
                    )
                if entity_ids:
                    await session.execute(
                        update(Entity)
                        .where(Entity.id.in_([uuid.UUID(i) for i in entity_ids]))
                        .values(last_seen_at=now)
                    )
                await session.commit()
        except Exception:
            return

    async def _entity_alias_match(self, character_id: str, query: str) -> list[dict]:
        """Cheap NER: look for any Entity whose canonical_name or alias appears
        as a substring of the query. Useful for proper-noun queries that
        wouldn't dominate the embedding space."""
        from app.models import Entity

        if not query:
            return []
        result = await self.db.execute(
            select(Entity).where(Entity.character_id == uuid.UUID(character_id))
        )
        q_lower = query.lower()
        out: list[dict] = []
        for entity in result.scalars().all():
            names: list[str] = []
            if entity.canonical_name:
                names.append(entity.canonical_name)
            for alias in entity.aliases or []:
                if isinstance(alias, str):
                    names.append(alias)
            if any(n and n.lower() in q_lower for n in names):
                out.append(
                    {
                        "_key": str(entity.id),
                        "entity_id": str(entity.id),
                        "canonical_name": entity.canonical_name,
                        "entity_type": entity.entity_type,
                        "aliases": entity.aliases,
                        "summary": entity.summary,
                    }
                )
        return out

    def _safe_expand(self, start: str, character_id: str, limit: int) -> list[dict]:
        """Wrap expand_related with the start vertex format Arango expects, and
        flatten the result so prompt_builder can treat it as a list of dicts."""
        try:
            self.graph.ensure_schema()
            aql = """
            FOR v, e IN 1..1 ANY @start GRAPH @graph_name
              FILTER v.character_id == @character_id
              LIMIT @limit
              RETURN v
            """
            cursor = self.graph.db.aql.execute(
                aql,
                bind_vars={
                    "start": start,
                    "graph_name": self.settings.arango_graph_name,
                    "character_id": character_id,
                    "limit": limit,
                },
            )
            return list(cursor)
        except Exception:
            return []

    async def get_runtime_prompt(self, character_id: str) -> str:
        character = await self.db.get(Character, uuid.UUID(character_id))
        if character and character.current_version_id:
            version = await self.db.get(CharacterVersion, character.current_version_id)
            if version and version.runtime_prompt:
                return version.runtime_prompt

        persona_result = await self.db.execute(
            select(CharacterPersona)
            .where(CharacterPersona.character_id == uuid.UUID(character_id))
            .order_by(CharacterPersona.version.desc())
            .limit(1)
        )
        memory_result = await self.db.execute(
            select(CharacterMemory)
            .where(CharacterMemory.character_id == uuid.UUID(character_id))
            .order_by(CharacterMemory.version.desc())
            .limit(1)
        )
        persona = persona_result.scalar_one_or_none()
        memory = memory_result.scalar_one_or_none()
        if persona or memory:
            return f"{persona.markdown_content if persona else ''}\n\n{memory.markdown_content if memory else ''}".strip()
        return ""

    async def _load_corrections(self, character_id: str) -> list[dict]:
        result = await self.db.execute(
            select(CharacterCorrection)
            .where(
                CharacterCorrection.character_id == uuid.UUID(character_id),
                CharacterCorrection.status == "active",
            )
            .order_by(CharacterCorrection.strength.desc(), CharacterCorrection.created_at.desc())
            .limit(20)
        )
        return [
            {"rule": (c.correction_rule or c.user_feedback or "").strip(), "type": c.rule_type}
            for c in result.scalars().all()
        ]

    async def _load_recent_messages(self, conversation_id: str, exclude_id=None, limit: int = 6) -> list[dict]:
        result = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(conversation_id))
            .order_by(Message.created_at.desc())
            .limit(limit + (1 if exclude_id else 0))
        )
        rows = list(result.scalars().all())
        rows.reverse()
        return [
            {"role": m.role, "content": m.content}
            for m in rows
            if (exclude_id is None or m.id != exclude_id)
        ][-limit:]

    async def _load_conversation_summary(self, conversation_id: str) -> str:
        conv = await self.db.get(Conversation, uuid.UUID(conversation_id))
        return (conv.summary or "") if conv else ""

    async def _resolve_response_style(self, character_id: str) -> str:
        """Get the character's response style. If 'auto', infer from sources:
        chat-log dominant → 'chat'; document/wiki dominant → 'novel';
        empty/unknown → 'novel' (let the persona's source material drive)."""
        from app.models import CharacterSource

        character = await self.db.get(Character, uuid.UUID(character_id))
        style = getattr(character, "response_style", "auto") or "auto"
        if style != "auto":
            return style
        rows = await self.db.execute(
            select(CharacterSource.source_type).where(
                CharacterSource.character_id == uuid.UUID(character_id)
            )
        )
        types = [t for (t,) in rows.all()]
        if not types:
            return "novel"
        chat_kinds = {"qq_chat", "wechat_chat", "imported_chat", "chatlog"}
        chat_n = sum(1 for t in types if t in chat_kinds)
        return "chat" if chat_n * 2 >= len(types) else "novel"

    def _format_evidence(self, items: list[dict]) -> list[dict]:
        evidence = []
        limit = self.settings.rag_chunk_char_limit
        for item in items[: self.settings.rag_rerank_top_n]:
            evidence.append(
                {
                    "memory_chunk_id": item.get("memory_chunk_id") or item.get("_key"),
                    "title": item.get("title"),
                    "content": (item.get("content") or "")[:limit],
                    "vector_similarity": item.get("vector_similarity") or item.get("similarity"),
                    "rerank_score": item.get("rerank_score"),
                }
            )
        return evidence

    @staticmethod
    def style_instruction(style: str) -> str:
        """Return the prompt block forcing reply style (chat | novel | auto)."""
        if style == "chat":
            return (
                "[回复风格: 真人聊天]\n"
                "- 像真人发即时消息一样，每条不超过 1-2 句。\n"
                "- **多条消息分隔规则**：要分多条短消息发出来时，用一个空行（即两次换行 \\n\\n）分隔。\n"
                "  - 1 条完整心情/想法 = 1 条消息（即一个段落，可以含一两次普通换行）\n"
                "  - 想到下一句 / 想换话题 / 想补充时 → 留空行另起一条\n"
                "  - 通常 2-4 条最合适，不要超过 5 条\n"
                "  - 不要为了凑条数把一句话拆开\n"
                "- **不要**写括号场景描写：(歪着头) (微笑) (管线摆动) 等都禁止。\n"
                "- **不要**写心理活动旁白：(她想着…) (内心独白) 都禁止。\n"
                "- **不要**用第三人称称呼自己（如『休比认为…』），用第一人称『我』。\n"
                "- **不要**用 ── 长破折号 / ──── 分割线 / 舞台指示。\n"
                "- 不用 markdown 格式，纯文本对话。"
            )
        if style == "novel":
            return (
                "[回复风格: 小说叙事]\n"
                "- 可以加入合适的动作 / 神态 / 场景描写（用括号包裹，简短克制）。\n"
                "- 可以使用第三人称视角辅助叙事，与对话穿插。\n"
                "- 像剧本或轻小说节奏，但避免把每一句都加上动作。"
            )
        # "auto" / unknown — leave model to follow the source's natural style
        return "[回复风格: 自由]\n- 跟随素材自身的叙事风格回复。"

    async def _resolve_and_bump_stickers(self, character_id: str, text: str) -> list[dict]:
        """For each [贴:xxx] tag in `text`, look up the sticker (per character),
        bump use_count, and return a serialisable list with signed URLs."""
        if not text:
            return []
        try:
            cid = uuid.UUID(character_id)
        except ValueError:
            return []
        names = sticker_service.find_tag_short_names(text)
        if not names:
            return []
        resolved = await sticker_service.resolve_tags(self.db, cid, text)
        if resolved:
            await sticker_service.bump_use_counts(self.db, cid, names)
        out: list[dict] = []
        for name in names:
            entry = resolved.get(name)
            if not entry:
                continue
            out.append(
                {
                    "short_name": entry["short_name"],
                    "caption": entry["caption"],
                    "sticker_id": entry["sticker_id"],
                    "url": sign_path(entry["rel_url"]),
                }
            )
        return out

    def build_messages(
        self,
        user_content: str,
        retrieval_context: dict,
        runtime_prompt: str,
        corrections: list[dict] | None = None,
        recent: list[dict] | None = None,
        summary: str | None = None,
        response_style: str = "auto",
        sticker_block: str = "",
        summary_struct: dict | None = None,
        working_memory: dict | None = None,
    ) -> list[dict]:
        # Chunk-level memories — preserved as-is for back-compat with the
        # legacy single-source flow.
        memories = retrieval_context.get("reranked") or retrieval_context.get("vector_matches") or []
        chunk_cap = self.settings.rag_chunk_char_limit
        total_cap = self.settings.rag_total_char_limit
        memory_text = prompt_builder.render_evidence_block(memories, chunk_cap, total_cap)

        # New LTM-source slots — render only when the multi-source retriever
        # produced data (older chat history with no events/prefs/entities still
        # gets the legacy chunk-only prompt without empty headers).
        events_block = prompt_builder.render_events_block(retrieval_context.get("events") or [])
        prefs_block = prompt_builder.render_preferences_block(retrieval_context.get("preferences") or [])
        entities_block = prompt_builder.render_entities_block(retrieval_context.get("entities") or [])
        related_block = prompt_builder.render_related_block(retrieval_context.get("related") or [])
        wm_block = prompt_builder.render_working_memory_block(working_memory)
        summary_block = prompt_builder.render_summary_block(summary_struct, summary or "")

        correction_text = "\n".join(
            f"- ({c.get('type')}) {c.get('rule')}" for c in (corrections or []) if c.get("rule")
        )
        recent_text = "\n".join(
            f"{m['role']}: {m['content']}" for m in (recent or []) if m.get("content")
        )

        # Compose the optional middle section so we don't emit empty headers.
        middle_sections = "\n\n".join(
            block for block in (events_block, prefs_block, entities_block, related_block, wm_block, summary_block) if block
        )

        system = f"""
你是一个角色模拟与关系记忆引擎。你必须严格按下列优先级行动：
1) [Layer 0 Hard Rules] 永远不可违反；
2) [Correction Rules] 用户已经给过的纠偏；
3) [Persona / Relationship Memory]；
4) [Related Events / Preferences / Entities] 本轮多源检索；
5) [Working Memory / Conversation Summary] 老对话状态；
6) [Relevant Memories] 检索片段；
7) [Recent Conversation] 最近 {self.settings.chat_recent_messages} 轮原文；
8) [User Message] 当前问题。

[Layer 0 Hard Rules]
- 不声称自己是真实人物本人。
- 不鼓励骚扰、跟踪或现实联系真实人物。
- 不编造没有证据的复合、表白、道歉。
- 涉及未成年、自残、暴力、色情时拒绝并安全提醒。

{self.style_instruction(response_style)}

[Correction Rules]
{correction_text or '（暂无）'}

[Persona / Relationship Memory]
{runtime_prompt or '当前角色尚未生成正式 Persona/Memory。'}

{middle_sections}

[Relevant Memories]
{memory_text or '暂无可用记忆。'}

{sticker_block}

[Recent Conversation]
{recent_text or '（无最近对话）'}
""".strip()
        # user_content may be a plain string (text-only LLM) or an OpenAI
        # multimodal content array (text + image_url). Both work uniformly
        # because OpenAI-compatible APIs accept either.
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ]

    async def call_chat(
        self,
        messages: list[dict],
        provider: str = "siliconflow",
        model: str | None = None,
    ) -> tuple[str, dict]:
        try:
            llm = get_registry().get(provider)
            if llm is None or not llm.configured:
                raise RuntimeError(f"provider {provider} not configured")
            response = await llm.chat_completion(
                messages=messages,
                model=model or self.settings.chat_model,
                temperature=0.7,
                top_p=0.7,
            )
            return response["choices"][0]["message"]["content"], {"ok": True}
        except Exception as exc:
            return f"模型服务暂时不可用：{exc}", {"ok": False, "error": str(exc)}
