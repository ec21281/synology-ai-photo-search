from typing import Any

import httpx

from .config import settings


class MLWorkerClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    async def embed_text(self, query: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{self.base_url}/embed/text", json={"query": query}
            )
            resp.raise_for_status()
            return resp.json()

    async def embed_image(self, filename: str, content: bytes, content_type: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=60.0) as client:
            files = {"file": (filename or "query.jpg", content, content_type or "image/jpeg")}
            resp = await client.post(f"{self.base_url}/embed/image", files=files)
            resp.raise_for_status()
            return resp.json()

    async def get_status(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{self.base_url}/status")
            resp.raise_for_status()
            return resp.json()

    async def trigger_scan(self, force: bool = True) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{self.base_url}/scan", json={"force": force})
            resp.raise_for_status()
            return resp.json()

    async def cluster_faces(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=300.0) as client:
            resp = await client.post(f"{self.base_url}/cluster-faces")
            resp.raise_for_status()
            return resp.json()


ml_client = MLWorkerClient(settings.ml_worker_url)
