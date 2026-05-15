from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Character, CharacterVersion


class VersionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_versions(self, character_id: str) -> list[dict]:
        result = await self.db.execute(
            select(CharacterVersion)
            .where(CharacterVersion.character_id == UUID(character_id))
            .order_by(CharacterVersion.version.desc())
        )
        rows = result.scalars().all()
        return [
            {
                "id": str(v.id),
                "version": v.version,
                "persona_id": str(v.persona_id) if v.persona_id else None,
                "memory_id": str(v.memory_id) if v.memory_id else None,
                "change_summary": v.change_summary,
                "created_at": v.created_at.isoformat() if v.created_at else None,
                "created_by": v.created_by,
            }
            for v in rows
        ]

    async def rollback(self, character_id: str, target_version_id: str, user_label: str = "user") -> dict:
        character = await self.db.get(Character, UUID(character_id))
        if not character:
            raise HTTPException(404, "character not found")
        target = await self.db.get(CharacterVersion, UUID(target_version_id))
        if not target or target.character_id != character.id:
            raise HTTPException(404, "version not found")

        result = await self.db.execute(
            select(CharacterVersion.version)
            .where(CharacterVersion.character_id == character.id)
            .order_by(CharacterVersion.version.desc())
            .limit(1)
        )
        latest = result.scalar_one_or_none() or 0
        new_version = int(latest) + 1
        new_row = CharacterVersion(
            character_id=character.id,
            version=new_version,
            persona_id=target.persona_id,
            memory_id=target.memory_id,
            runtime_prompt=target.runtime_prompt,
            change_summary=f"Rollback to v{target.version}",
            created_by=user_label,
        )
        self.db.add(new_row)
        await self.db.flush()
        character.current_version_id = new_row.id
        await self.db.commit()
        return {"version": new_version, "version_id": str(new_row.id)}
