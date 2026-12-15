import hmac
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from aihub_mods.mod_compiler import ModCompiler


class ModControl:
    def __init__(self, directory: Path, token: str) -> None:
        self.directory = directory
        self.token = token

    def install(self, router: APIRouter) -> None:
        control = APIRouter(prefix="/control", dependencies=[Depends(self.authorize)])

        @control.post("/compile")
        async def compile_mod(request: Request) -> Response:
            content = await self.read_body(request, ModCompiler.MAX_ARCHIVE_BYTES)
            archive = await ModCompiler(self.directory).compile(content)
            return Response(archive, media_type="application/zip", headers={"Cache-Control": "no-store"})

        router.include_router(control)

    def authorize(self, request: Request) -> None:
        if not self.token:
            raise HTTPException(503, "Open WebUI mod management has no configured provisioning credential")
        supplied = request.headers.get("authorization", "")
        if not hmac.compare_digest(supplied.encode(), f"Bearer {self.token}".encode()):
            raise HTTPException(403, "Open WebUI mod management requires the platform provisioning credential")

    @staticmethod
    async def read_body(request: Request, maximum: int) -> bytes:
        result = bytearray()
        async for chunk in request.stream():
            if len(result) + len(chunk) > maximum:
                raise HTTPException(413, "Mod management request exceeds its size limit")
            result.extend(chunk)
        return bytes(result)
