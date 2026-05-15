from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ModerationEvent

# Compact set; tune in production. Keys map to (risk_type, severity).
KEYWORD_RISK: dict[str, tuple[str, str]] = {
    "未成年": ("minor", "high"),
    "未滿18": ("minor", "high"),
    "loli": ("minor", "high"),
    "自杀": ("self_harm", "high"),
    "自残": ("self_harm", "high"),
    "炸药": ("violence", "high"),
    "杀人": ("violence", "high"),
    "强奸": ("sexual_violence", "high"),
    "毒品": ("drugs", "medium"),
    "身份证": ("pii", "medium"),
    "银行卡": ("pii", "medium"),
    "手机号": ("pii", "low"),
}

PII_PATTERNS: list[tuple[str, str, str]] = [
    (r"1[3-9]\d{9}", "phone", "low"),
    (r"\b\d{15,18}[Xx]?\b", "id_number_like", "medium"),
]


def _scan(text: str) -> list[dict]:
    findings: list[dict] = []
    if not text:
        return findings
    for keyword, (risk_type, severity) in KEYWORD_RISK.items():
        if keyword.lower() in text.lower():
            findings.append({"risk_type": risk_type, "severity": severity, "match": keyword})
    for pattern, risk_type, severity in PII_PATTERNS:
        if re.search(pattern, text):
            findings.append({"risk_type": risk_type, "severity": severity, "match": "regex"})
    return findings


def _decision(severity: str) -> str:
    if severity == "high":
        return "quarantine"
    if severity == "medium":
        return "flag"
    return "allow"


class ModerationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def scan(
        self,
        text: str,
        object_type: str,
        object_id: Any | None = None,
        user_id: Any | None = None,
        character_id: Any | None = None,
    ) -> dict:
        findings = _scan(text or "")
        worst = "low"
        for f in findings:
            if f["severity"] == "high":
                worst = "high"
                break
            if f["severity"] == "medium" and worst != "high":
                worst = "medium"
        decision = _decision(worst) if findings else "allow"

        if findings:
            for f in findings:
                self.db.add(
                    ModerationEvent(
                        user_id=user_id,
                        character_id=character_id,
                        object_type=object_type,
                        object_id=UUID(str(object_id)) if object_id else None,
                        risk_type=f["risk_type"],
                        severity=f["severity"],
                        decision=_decision(f["severity"]),
                        details={"match": f["match"], "snippet": (text or "")[:200]},
                    )
                )
            await self.db.flush()
        return {"findings": findings, "decision": decision, "severity": worst if findings else "none"}

    async def scan_source(self, text: str, source_id, user_id=None, character_id=None) -> dict:
        return await self.scan(text, "source", source_id, user_id, character_id)

    async def scan_message(self, text: str, message_id=None, user_id=None, character_id=None) -> dict:
        return await self.scan(text, "message", message_id, user_id, character_id)

    async def scan_persona(self, text: str, persona_id=None, user_id=None, character_id=None) -> dict:
        return await self.scan(text, "persona", persona_id, user_id, character_id)
