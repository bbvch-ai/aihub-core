import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx


class ModInitializer:
    """Compile with the host image, then reconcile through ordinary SysAdmin authorization."""

    RETRY_DELAYS = (1, 2, 4, 8, 15) + (30,) * 9

    def __init__(self, base_url: str, token: str) -> None:
        if not base_url or not token:
            raise ValueError("Mod initialization needs AIHUB_SYSADMIN_API_URL and AIHUB_SUPERUSER_API_KEY")
        self.http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            timeout=120,
            headers={"Authorization": f"Bearer {token}"},
        )

    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        attempt = 0
        while True:
            try:
                response = await self.http.request(method, "admin/openwebui-mods/" + path, **kwargs)
            except httpx.TransportError as error:
                failure = RuntimeError(f"Mod initialization {method} {path} failed: {type(error).__name__}: {error}")
            else:
                if response.status_code < 400:
                    return response
                failure = RuntimeError(
                    f"Mod initialization {method} {path} failed: HTTP {response.status_code}: {response.text[:1000]}"
                )
                if response.status_code != 429 and response.status_code < 500:
                    raise failure
            if attempt == len(self.RETRY_DELAYS):
                raise failure
            delay = self.RETRY_DELAYS[attempt]
            attempt += 1
            logging.getLogger(__name__).warning("%s; retry %s in %s seconds", failure, attempt, delay)
            await asyncio.sleep(delay)

    async def run(self) -> None:
        async with self.http:
            host = (await self.request("GET", "host")).json()
            local = json.loads(Path(__file__).with_name("compatibility.json").read_bytes())
            if host["compatibility"] != local:
                raise RuntimeError("Initializer image differs from the running Open WebUI host")
            for mod_id in (await self.request("GET", "builtins")).json():
                await self.request("POST", f"builtins/{mod_id}/install")
                print(f"Installed: {mod_id}", flush=True)
            global_state = (await self.request("POST", "global/reconcile")).json()
            print(
                json.dumps({"status": "restart_required" if global_state["restart_required"] else "ready"}), flush=True
            )


if __name__ == "__main__":
    asyncio.run(
        ModInitializer(
            os.environ.get("AIHUB_SYSADMIN_API_URL", ""), os.environ.get("AIHUB_SUPERUSER_API_KEY", "")
        ).run()
    )
