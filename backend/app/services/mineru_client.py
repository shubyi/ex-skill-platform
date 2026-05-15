import time
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings


class MinerUClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.mineru_api_base.rstrip("/")

    @property
    def auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.mineru_api_token}",
            "Content-Type": "application/json",
        }

    async def submit_agent_url(self, url: str, file_name: str | None = None, **options) -> dict:
        payload = {"url": url, **options}
        if file_name:
            payload["file_name"] = file_name
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(f"{self.base_url}/api/v1/agent/parse/url", json=payload)
            response.raise_for_status()
            return response.json()

    async def submit_agent_file(self, file_name: str, **options) -> dict:
        payload = {"file_name": file_name, **options}
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(f"{self.base_url}/api/v1/agent/parse/file", json=payload)
            response.raise_for_status()
            return response.json()

    async def upload_to_signed_url(self, file_url: str, data: bytes) -> int:
        async with httpx.AsyncClient(timeout=180) as client:
            response = await client.put(file_url, content=data)
            response.raise_for_status()
            return response.status_code

    async def get_agent_result(self, task_id: str) -> dict:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.get(f"{self.base_url}/api/v1/agent/parse/{task_id}")
            response.raise_for_status()
            return response.json()

    async def submit_precise_url(self, url: str, data_id: str, **options) -> dict:
        payload = {
            "url": url,
            "data_id": data_id,
            "model_version": self.settings.mineru_default_model_version,
            **options,
        }
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{self.base_url}/api/v4/extract/task", headers=self.auth_headers, json=payload
            )
            response.raise_for_status()
            return response.json()

    async def get_precise_task(self, task_id: str) -> dict:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.get(
                f"{self.base_url}/api/v4/extract/task/{task_id}", headers=self.auth_headers
            )
            response.raise_for_status()
            return response.json()

    async def submit_precise_url_batch(self, files: list[dict], **options) -> dict:
        payload = {
            "files": files,
            "model_version": self.settings.mineru_default_model_version,
            **options,
        }
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{self.base_url}/api/v4/extract/task/batch", headers=self.auth_headers, json=payload
            )
            response.raise_for_status()
            return response.json()

    async def get_precise_batch(self, batch_id: str) -> dict:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.get(
                f"{self.base_url}/api/v4/extract-results/batch/{batch_id}", headers=self.auth_headers
            )
            response.raise_for_status()
            return response.json()

    async def download_text(self, url: str) -> str:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.text
