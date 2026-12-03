import hashlib
import re
from typing import Any, Literal

import httpx

from aihub_mods.global_mod_snapshot import GlobalModSnapshot


class GlobalModClient:
    MAX_ARCHIVE_BYTES = 16 * 1024 * 1024

    def __init__(self, base_url: str, token: str) -> None:
        self.http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/internal/openwebui-mods/",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
            follow_redirects=False,
        )

    async def _read(self, path: str, media_type: str, maximum: int) -> bytes:
        async with self.http.stream("GET", path) as response:
            response.raise_for_status()
            if response.headers.get("content-type", "").split(";", 1)[0] != media_type:
                raise ValueError("Unexpected global mod response type")
            content = bytearray()
            async for chunk in response.aiter_bytes():
                if len(content) + len(chunk) > maximum:
                    raise ValueError("Global mod response exceeds its size limit")
                content.extend(chunk)
            return bytes(content)

    async def snapshot(self) -> GlobalModSnapshot:
        content = await self._read("global", "application/json", 128 * 1024)
        return GlobalModSnapshot.model_validate_json(content)

    async def archive(self, kind: Literal["sources", "publications"], revision: str) -> bytes:
        if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision):
            raise ValueError("Invalid global mod archive revision")
        content = await self._read(f"archives/{kind}/{revision}", "application/zip", self.MAX_ARCHIVE_BYTES)
        if hashlib.sha256(content).hexdigest() != revision:
            raise ValueError("Global mod archive failed its integrity check")
        return content

    async def report(self, worker_id: str, state: dict[str, Any]) -> None:
        response = await self.http.put(f"workers/{worker_id}", json=state)
        response.raise_for_status()
