"""Online promotion: turn recent conversation into long-term memory.

Triggered every N user/assistant turns (and on conversation close), this
service walks the most recent messages, asks the LLM to extract candidate
memories of three types (event / preference / fact), scores each one with a
no-LLM heuristic (salience + recurrence + emotional_intensity), and decides
where to land it:

  score >= PROMOTE_FLOOR    → write directly into LTM
                              (MemoryEvent / UserPreference)
  score in HOLD_BAND        → store in MemoryCandidate; if it recurs in a
                              later promotion cycle (recurrence_count++) and
                              crosses PROMOTE_FLOOR, promote then.
  score < HOLD_FLOOR        → drop on the floor.

Dedupe vs existing LTM is by exact target/title match for V1; the
embedding-based "cosine sim > 0.9 → merge" path is a follow-up that needs
the LTM rows to all be embedded first (see embed_pending_chunks pattern).
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    MemoryCandidate,
    MemoryEvent,
    Message,
    UserPreference,
)
from app.services.extractor_llm import extractor_chat
from app.services.runtime_settings import effective_settings
from app.services.salience_scorer import _EMOTION_KW, score_chunk
from app.services.siliconflow_client import SiliconFlowClient

# Module-level defaults are still used by the unit tests (which import
# HOLD_FLOOR / PROMOTE_FLOOR for assertions). Production code reads the
# effective values via runtime_settings so admins can tune live.
PROMOTE_FLOOR = 80
HOLD_FLOOR = 50
RECENCY_MESSAGES = 12          # how many recent messages to scan
TURN_TRIGGER_INTERVAL = 6      # promotion fires every N user+assistant turns


class MemoryPromotionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
        self.siliconflow = SiliconFlowClient()
        self._overrides_loaded = False

    async def _ensure_overrides(self) -> None:
        if self._overrides_loaded:
            return
        try:
            self.settings = await effective_settings(self.db)
        except Exception:
            # If the system_settings table isn't reachable (e.g. tests),
            # fall back to env-baseline settings.
            pass
        self._overrides_loaded = True

    async def maybe_promote(self, conversation_id: str, character_id: str, total_turns: int) -> dict:
        """Cheap gate — only call the LLM if we hit the trigger interval.
        Returns a stats dict so caller can log/inspect; never raises."""
        await self._ensure_overrides()
        interval = getattr(self.settings, "promotion_turn_interval", TURN_TRIGGER_INTERVAL)
        if total_turns <= 0 or total_turns % interval != 0:
            return {"triggered": False}
        try:
            return await self.promote(conversation_id, character_id)
        except Exception as exc:
            return {"triggered": True, "error": str(exc)}

    async def promote(self, conversation_id: str, character_id: str) -> dict:
        await self._ensure_overrides()
        promote_floor = int(getattr(self.settings, "promotion_promote_floor", PROMOTE_FLOOR))
        hold_floor = int(getattr(self.settings, "promotion_hold_floor", HOLD_FLOOR))

        messages = await self._load_recent(conversation_id)
        if not messages:
            return {"triggered": True, "messages": 0, "candidates": 0, "promoted": 0, "held": 0, "dropped": 0}
        transcript = "\n".join(
            f"{m.role}: {(m.content or '').strip()}" for m in messages if (m.content or "").strip()
        )[:9000]
        if not transcript:
            return {"triggered": True, "messages": len(messages), "candidates": 0, "promoted": 0, "held": 0, "dropped": 0}

        candidates = await self._llm_extract_candidates(transcript)
        # Promotion-bridge: each new conversation candidate is first matched
        # against pending build-tier candidates by centroid cosine similarity.
        # Matched candidates skip the normal write-new-row flow — they bump
        # the build candidate's recurrence_count and (if recurrence reaches
        # the configured threshold) promote it to LTM directly.
        bridge_result = await self._match_build_candidates(character_id, conversation_id, candidates)
        bridged_promoted = sum(1 for v in bridge_result.values() if v == "promoted")
        bridged_held = sum(1 for v in bridge_result.values() if v == "bridged")

        promoted = held = dropped = 0
        for i, cand in enumerate(candidates):
            if i in bridge_result:
                # Already absorbed into a matching build-tier candidate.
                continue
            score, breakdown = self._score(cand, transcript)
            cand_type = cand.get("type")
            if score >= promote_floor:
                ok = await self._promote_to_ltm(character_id, conversation_id, cand)
                if ok:
                    promoted += 1
                else:
                    # Couldn't promote (e.g. dedupe hit) — log as merged candidate
                    await self._record_candidate(
                        character_id, conversation_id, cand_type, cand, score, breakdown, status="merged"
                    )
                    held += 1
            elif score >= hold_floor:
                await self._record_candidate(
                    character_id, conversation_id, cand_type, cand, score, breakdown, status="pending"
                )
                held += 1
            else:
                dropped += 1
        await self.db.commit()
        return {
            "triggered": True,
            "messages": len(messages),
            "candidates": len(candidates),
            "promoted": promoted + bridged_promoted,
            "held": held + bridged_held,
            "dropped": dropped,
            "bridged": len(bridge_result),
        }

    async def _load_recent(self, conversation_id: str) -> list[Message]:
        recency = int(getattr(self.settings, "promotion_recency_messages", RECENCY_MESSAGES))
        result = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(conversation_id))
            .order_by(Message.created_at.desc())
            .limit(recency)
        )
        rows = list(result.scalars().all())
        rows.reverse()
        return rows

    async def _llm_extract_candidates(self, transcript: str) -> list[dict]:
        prompt = f"""
你正在分析一段角色与用户的对话，从里面提炼**值得记住的长期记忆**。
只关注：
- event：发生过的事（一次具体经历，不是泛泛话题）
- preference：用户表达过的喜好/厌恶（"我喜欢/讨厌/想要 X"）
- fact：用户透露的稳定事实（住址/职业/家人/重要日期）

输出严格 JSON：
{{"items":[{{"type":"event|preference|fact","title":"短标题","content":"1-2 句详述","emotion":"情绪标签或空","subject":"user|character"}}]}}

要求：
- 没找到就返回 {{"items": []}}。
- 不要重复对话原文，要抽象出"以后还有用"的核心。
- 不要编造对话里没说过的事。

对话：
{transcript}

只输出 JSON。
""".strip()
        try:
            response = await extractor_chat(
                self.settings,
                self.siliconflow,
                messages=[
                    {"role": "system", "content": "你只能输出严格 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                top_p=0.5,
                stream=False,
                enable_thinking=False,
            )
            data = _parse_json(response["choices"][0]["message"]["content"])
        except Exception:
            return []
        if not isinstance(data, dict):
            return []
        items = data.get("items") if isinstance(data.get("items"), list) else []
        clean: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            t = (item.get("type") or "").strip().lower()
            if t not in {"event", "preference", "fact"}:
                continue
            title = (item.get("title") or "").strip()
            content = (item.get("content") or "").strip()
            if not (title or content):
                continue
            clean.append(
                {
                    "type": t,
                    "title": title[:200],
                    "content": content[:1000],
                    "emotion": (item.get("emotion") or "").strip() or None,
                    "subject": (item.get("subject") or "user").strip().lower(),
                }
            )
        return clean

    @staticmethod
    def _score(cand: dict, transcript: str) -> tuple[int, dict]:
        body = (cand.get("content") or cand.get("title") or "").strip()
        importance = score_chunk(body)
        # Type-aware importance floor: preference/fact candidates are
        # inherently meaningful long-term even when the abstracted body
        # lacks emotion/conflict keywords (those live in the original
        # user statement, not in the LLM's distilled title/content).
        if cand.get("type") in {"preference", "fact"}:
            importance = max(importance, 50)
        # Recurrence: literal title rarely matches transcript verbatim
        # ("喜爱拿铁" vs. "我喜欢拿铁"). Tokenize the title and use the
        # max hit count across CJK-2grams + ASCII words instead.
        title = cand.get("title") or ""
        title_tokens = _RECURRENCE_TOKEN_RE.findall(title)
        recurrence_hits = (
            max((transcript.count(t) for t in title_tokens), default=0)
            if title_tokens else 0
        )
        recurrence = min(100, 40 + recurrence_hits * 12)
        # Emotional intensity: count of emotion keywords in body + transcript context.
        emotion_hits = sum(1 for kw in _EMOTION_KW if kw in body)
        if cand.get("emotion"):
            emotion_hits += 1
        emotional_intensity = min(100, 30 + emotion_hits * 15)
        # Future usefulness — heuristic: facts > preferences > events for
        # long-term reuse weight, since a fact like "住在上海" stays useful
        # forever, a preference 大概率长期有用，event 单次性更强。
        future_usefulness = {"fact": 80, "preference": 70, "event": 55}.get(cand.get("type"), 50)
        score = round(
            importance * 0.30
            + recurrence * 0.25
            + emotional_intensity * 0.25
            + future_usefulness * 0.20
        )
        breakdown = {
            "importance": importance,
            "recurrence": recurrence,
            "emotional_intensity": emotional_intensity,
            "future_usefulness": future_usefulness,
        }
        return min(100, max(0, int(score))), breakdown

    async def _match_build_candidates(
        self, character_id: str, conversation_id: str, candidates: list[dict]
    ) -> dict[int, str]:
        """Try to bridge each new conversation candidate to a pending build-
        tier candidate via cosine sim of (LLM-distilled text) ↔ (cluster
        centroid). Returns {new_candidate_index: "promoted"|"bridged"} for
        candidates that were absorbed (callers should skip writing those).
        """
        if not candidates:
            return {}

        threshold = float(getattr(self.settings, "promotion_bridge_threshold", 0.75))
        promote_after = int(getattr(self.settings, "promotion_bridge_promote_after", 2))

        # Pull pending build-tier candidates (only ones with a centroid;
        # legacy rows from before the bridge feature have no centroid and
        # can't be matched).
        rows = (await self.db.execute(
            select(MemoryCandidate).where(
                MemoryCandidate.character_id == uuid.UUID(character_id),
                MemoryCandidate.status == "pending",
            )
        )).scalars().all()
        pool: list[tuple[MemoryCandidate, np.ndarray]] = []
        for bc in rows:
            centroid = (bc.payload or {}).get("centroid")
            if not centroid:
                continue
            try:
                vec = np.asarray(centroid, dtype=np.float32)
            except Exception:
                continue
            if vec.ndim != 1 or vec.size == 0:
                continue
            pool.append((bc, vec))
        if not pool:
            return {}

        # Embed all new candidate texts in one batch — saves N API calls.
        texts = [
            (c.get("title") or "") + "\n" + (c.get("content") or "")
            for c in candidates
        ]
        try:
            resp = await self.siliconflow.create_embeddings(texts)
            new_vecs = np.asarray(
                [d["embedding"] for d in resp["data"]], dtype=np.float32
            )
        except Exception:
            return {}

        # Cosine sim N×M via normalised matmul.
        new_norms = np.linalg.norm(new_vecs, axis=1, keepdims=True)
        new_norms[new_norms == 0] = 1.0
        new_normed = new_vecs / new_norms
        bcs = np.asarray([v for _, v in pool], dtype=np.float32)
        bc_norms = np.linalg.norm(bcs, axis=1, keepdims=True)
        bc_norms[bc_norms == 0] = 1.0
        bc_normed = bcs / bc_norms
        sims = new_normed @ bc_normed.T

        result: dict[int, str] = {}
        used_build: set[int] = set()
        # For each new candidate, take its best build match above threshold;
        # each build candidate can only be claimed once per promotion cycle
        # (so two new candidates don't both bump the same build row).
        for ni in range(sims.shape[0]):
            order = np.argsort(-sims[ni])
            best_bi = None
            for bi in order:
                if int(bi) in used_build:
                    continue
                if float(sims[ni][bi]) < threshold:
                    break
                best_bi = int(bi)
                break
            if best_bi is None:
                continue
            used_build.add(best_bi)
            bc = pool[best_bi][0]
            sim = float(sims[ni][best_bi])
            bc.recurrence_count = (bc.recurrence_count or 1) + 1
            bc.score = min(100, (bc.score or 0) + 5)
            bc.payload = {
                **(bc.payload or {}),
                "last_match_sim": round(sim, 4),
                "last_match_at": datetime.now(timezone.utc).isoformat(),
            }
            if (bc.recurrence_count or 0) >= promote_after:
                ok = await self._promote_build_candidate(
                    character_id, conversation_id, bc, candidates[ni]
                )
                result[ni] = "promoted" if ok else "bridged"
            else:
                result[ni] = "bridged"
        return result

    async def _promote_build_candidate(
        self,
        character_id: str,
        conversation_id: str,
        bc: MemoryCandidate,
        fresh_cand: dict,
    ) -> bool:
        """Promote a build-tier candidate to LTM using the freshly-distilled
        conversation candidate as the LTM record content (it's already
        cleaned by the LLM — no need to summarise the whole cluster again)."""
        cand_type = bc.candidate_type
        ok = False
        if cand_type in {"event", "relationship"}:
            ok = await self._promote_event(character_id, conversation_id, fresh_cand)
        elif cand_type in {"preference", "fact"}:
            ok = await self._promote_preference(character_id, fresh_cand)
        if ok:
            bc.status = "promoted"
            bc.promoted_to_id = None  # populated by alembic data fix later if needed
        return ok

    async def _promote_to_ltm(
        self, character_id: str, conversation_id: str, cand: dict
    ) -> bool:
        cand_type = cand.get("type")
        if cand_type == "event":
            return await self._promote_event(character_id, conversation_id, cand)
        if cand_type in {"preference", "fact"}:
            # Both land in UserPreference; "fact" is just a preference with
            # polarity=prefer (or like) — keeps the surface area small.
            return await self._promote_preference(character_id, cand)
        return False

    async def _promote_event(self, character_id: str, conversation_id: str, cand: dict) -> bool:
        title = cand.get("title") or ""
        # Dedupe by exact title within this character.
        existing = await self.db.execute(
            select(MemoryEvent).where(
                MemoryEvent.character_id == uuid.UUID(character_id),
                MemoryEvent.title == title[:255],
            )
        )
        if existing.scalar_one_or_none():
            return False
        event = MemoryEvent(
            character_id=uuid.UUID(character_id),
            title=title[:255],
            summary=cand.get("content") or "",
            significance=None,
            participants=[],
            source_chunk_ids=[],
            time_start=datetime.now(timezone.utc),
            time_end=datetime.now(timezone.utc),
            salience_score=score_chunk(cand.get("content") or ""),
            confidence=70,
            embedding_status="pending",
            status="active",
            meta={"source": "promotion", "conversation_id": conversation_id},
        )
        self.db.add(event)
        await self.db.flush()
        return True

    async def _promote_preference(self, character_id: str, cand: dict) -> bool:
        target = (cand.get("title") or cand.get("content") or "").strip()[:255]
        if not target:
            return False
        polarity = "like" if cand.get("type") == "preference" else "prefer"
        subject = cand.get("subject") or "user"
        # Dedupe.
        existing = await self.db.execute(
            select(UserPreference).where(
                UserPreference.character_id == uuid.UUID(character_id),
                UserPreference.subject == subject,
                UserPreference.target == target,
            )
        )
        if existing.scalar_one_or_none():
            return False
        pref = UserPreference(
            character_id=uuid.UUID(character_id),
            subject=subject,
            polarity=polarity,
            target=target,
            strength=60,
            evidence_chunk_ids=[],
            embedding_status="pending",
            status="active",
            meta={"source": "promotion", "raw": cand.get("content")},
        )
        self.db.add(pref)
        await self.db.flush()
        return True

    async def _record_candidate(
        self,
        character_id: str,
        conversation_id: str,
        cand_type: str,
        cand: dict,
        score: int,
        breakdown: dict,
        status: str,
    ) -> None:
        title = cand.get("title") or ""
        # Bump recurrence_count if a candidate with the same (character, type, title)
        # already sits in the holding pen.
        existing = await self.db.execute(
            select(MemoryCandidate).where(
                MemoryCandidate.character_id == uuid.UUID(character_id),
                MemoryCandidate.candidate_type == cand_type,
            )
        )
        match = None
        for row in existing.scalars().all():
            if (row.payload or {}).get("title") == title:
                match = row
                break
        if match:
            match.recurrence_count = (match.recurrence_count or 1) + 1
            match.score = max(match.score or 0, score)
            match.score_breakdown = breakdown
            match.status = status
            return
        self.db.add(
            MemoryCandidate(
                character_id=uuid.UUID(character_id),
                conversation_id=uuid.UUID(conversation_id) if conversation_id else None,
                candidate_type=cand_type,
                payload=cand,
                score=score,
                score_breakdown=breakdown,
                recurrence_count=1,
                status=status,
            )
        )


_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")

# Title tokeniser for recurrence matching: 2+-char CJK runs and 3+-char
# ASCII words. Keeps `拿铁` as one token, ignores 1-char particles/grams.
_RECURRENCE_TOKEN_RE = re.compile(r"[一-鿿]{2,}|[A-Za-z]{3,}")


def _parse_json(text: str):
    if not text:
        return None
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = _JSON_BLOCK_RE.search(text)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
