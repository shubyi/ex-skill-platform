from __future__ import annotations

import json
import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import CharacterCorrection
from app.services.extractor_llm import extractor_chat
from app.services.runtime_settings import effective_settings
from app.services.siliconflow_client import SiliconFlowClient


class CorrectionService:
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
            pass
        self._overrides_loaded = True

    async def create_correction(
        self,
        character_id: str,
        user_id,
        user_feedback: str,
        original_assistant_message: str | None = None,
        conversation_id: str | None = None,
        message_id: str | None = None,
    ) -> CharacterCorrection:
        rule, rule_type, strength = await self._distill_rule(user_feedback, original_assistant_message)
        correction = CharacterCorrection(
            character_id=UUID(character_id),
            user_id=user_id,
            conversation_id=UUID(conversation_id) if conversation_id else None,
            message_id=UUID(message_id) if message_id else None,
            original_assistant_message=original_assistant_message,
            user_feedback=user_feedback,
            correction_rule=rule,
            rule_type=rule_type,
            strength=strength,
            status="active",
        )
        self.db.add(correction)
        await self.db.commit()
        await self.db.refresh(correction)
        return correction

    async def list_active(self, character_id: str) -> list[CharacterCorrection]:
        result = await self.db.execute(
            select(CharacterCorrection)
            .where(
                CharacterCorrection.character_id == UUID(character_id),
                CharacterCorrection.status == "active",
            )
            .order_by(CharacterCorrection.created_at.desc())
            .limit(50)
        )
        return list(result.scalars().all())

    async def list_all(self, character_id: str) -> list[CharacterCorrection]:
        result = await self.db.execute(
            select(CharacterCorrection)
            .where(CharacterCorrection.character_id == UUID(character_id))
            .order_by(CharacterCorrection.created_at.desc())
        )
        return list(result.scalars().all())

    async def deactivate(self, correction_id: str) -> None:
        correction = await self.db.get(CharacterCorrection, UUID(correction_id))
        if correction:
            correction.status = "removed"
            await self.db.commit()

    async def _distill_rule(self, feedback: str, original: str | None) -> tuple[str, str, int]:
        await self._ensure_overrides()
        prompt = f"""
你是一个角色 Skill 维护助手。把用户对 AI 回复的纠正反馈，提炼成一条 character correction rule。
要求 JSON 输出，字段：rule（中文一句，描述 ta 应该 / 不应该怎么说），rule_type（style|memory|tone|topic|fact），strength（1-100）。

[原 AI 回复]
{original or ''}

[用户反馈]
{feedback}

只输出 JSON，不要解释。
""".strip()
        try:
            response = await extractor_chat(
                self.settings,
                self.siliconflow,
                messages=[
                    {"role": "system", "content": "你只能输出严格 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.0,
                top_p=0.5,
                max_tokens=400,
                stream=False,
                enable_thinking=False,
            )
            content = response["choices"][0]["message"]["content"]
            data = self._extract_json(content)
            rule = (data.get("rule") or feedback).strip()
            rule_type = (data.get("rule_type") or "style").strip()
            strength = int(data.get("strength") or 70)
            return rule, rule_type, max(1, min(100, strength))
        except Exception:
            return feedback.strip(), "style", 70

    @staticmethod
    def _extract_json(text: str) -> dict:
        text = text.strip()
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return {}
        try:
            return json.loads(match.group(0))
        except Exception:
            return {}
