from __future__ import annotations

import asyncio
import time
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CharacterSource, DocumentParseJob, SourceFragment
from app.services.mineru_client import MinerUClient


class DocumentParseService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.mineru = MinerUClient()

    async def parse_local_file_with_agent(self, source: CharacterSource, path: Path, data: bytes) -> dict:
        submit = await self.mineru.submit_agent_file(
            file_name=source.original_filename or path.name,
            language="ch",
            enable_table=True,
            is_ocr=False,
            enable_formula=True,
        )
        task_id = submit["data"]["task_id"]
        file_url = submit["data"]["file_url"]

        job = DocumentParseJob(
            character_id=source.character_id,
            source_id=source.id,
            provider="mineru",
            mode="agent_file",
            model_version="pipeline-light",
            mineru_task_id=task_id,
            data_id=str(source.id),
            state="waiting-file",
            request_payload={"file_name": source.original_filename, "mode": "agent_file"},
            response_payload=submit,
        )
        self.db.add(job)
        source.status = "mineru_uploading"
        source.meta = {**(source.meta or {}), "mineru_task_id": task_id}
        await self.db.flush()

        await self.mineru.upload_to_signed_url(file_url, data)
        source.status = "mineru_running"
        job.state = "running"
        await self.db.flush()

        result = await self._poll_agent(task_id)
        job.response_payload = result
        job.state = result["data"].get("state", "unknown")
        if job.state == "done":
            markdown_url = result["data"]["markdown_url"]
            markdown = await self.mineru.download_text(markdown_url)
            job.markdown_url = markdown_url
            source.status = "parsed"
            source.meta = {**(source.meta or {}), "markdown_url": markdown_url}
            fragment = SourceFragment(
                character_id=source.character_id,
                source_id=source.id,
                fragment_index=0,
                raw_text=markdown,
                clean_text=markdown.strip(),
                meta={"parser": "mineru_agent", "markdown_url": markdown_url},
            )
            self.db.add(fragment)
            await self.db.commit()
            return {"status": "parsed", "task_id": task_id, "markdown_url": markdown_url, "fragment_id": str(fragment.id)}

        source.status = "parse_failed"
        job.err_code = str(result["data"].get("err_code", ""))
        job.err_msg = result["data"].get("err_msg", "MinerU parse failed")
        await self.db.commit()
        return {"status": "failed", "task_id": task_id, "error": job.err_msg}

    async def _poll_agent(self, task_id: str, timeout: int = 300, interval: int = 3) -> dict:
        start = time.time()
        last = None
        while time.time() - start < timeout:
            result = await self.mineru.get_agent_result(task_id)
            last = result
            state = result.get("data", {}).get("state")
            if state in {"done", "failed"}:
                return result
            await asyncio.sleep(interval)
        return last or {"code": -1, "data": {"state": "failed", "err_msg": "poll timeout"}}
