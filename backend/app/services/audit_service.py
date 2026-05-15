from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


class AuditService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def log(
        self,
        action: str,
        user_id: Any | None = None,
        character_id: Any | None = None,
        request: Request | None = None,
        meta: dict | None = None,
    ) -> AuditLog:
        ip = None
        ua = None
        if request is not None:
            client = request.client
            ip = client.host if client else None
            ua = request.headers.get("user-agent")
        entry = AuditLog(
            user_id=user_id,
            character_id=character_id,
            action=action,
            ip_address=ip,
            user_agent=ua,
            meta=meta or {},
        )
        self.db.add(entry)
        await self.db.flush()
        return entry
