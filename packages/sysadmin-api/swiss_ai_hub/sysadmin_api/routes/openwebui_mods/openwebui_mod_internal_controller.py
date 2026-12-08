import hmac
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import Depends, HTTPException, Path, Request, Response
from mypy_boto3_s3 import S3Client
from redis.asyncio import Redis
from swiss_ai_hub.core.auth import AuthHandler
from swiss_ai_hub.core.infrastructure import use_redis, use_s3
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiSettings
from swiss_ai_hub.core.routes import Controller

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_committed_state import (
    OpenWebuiModCommittedState,
)
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_worker_heartbeat import (
    OpenWebuiModWorkerHeartbeat,
)
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_global_service import OpenWebuiModGlobalService
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_service import OpenWebuiModService
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_workers import OpenWebuiModWorkers


class OpenWebuiModInternalController(Controller):
    """Private service delivery remains available while every Open WebUI worker is down."""

    def __init__(self, *, auth: AuthHandler, route: str = "/internal/openwebui-mods") -> None:
        super().__init__(auth=auth, route=route)
        self.router.dependencies.append(Depends(self._authorize))
        self.router.include_in_schema = False

    @staticmethod
    def _authorize(request: Request) -> None:
        token = OpenWebuiSettings().SCIM_TOKEN.get_secret_value()
        authorization = request.headers.get("authorization", "")
        if not token or not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "Invalid Open WebUI service credentials.")

    def global_configuration(self) -> Self:
        @self.router.get("/global")
        async def get_openwebui_committed_mods() -> OpenWebuiModCommittedState:
            return await OpenWebuiModGlobalService.committed()

        return self

    def archives(self) -> Self:
        @self.router.get("/archives/{kind}/{revision}")
        async def get_openwebui_mod_archive(
            kind: Literal["sources", "publications"],
            revision: Annotated[str, Path(pattern=r"^[a-f0-9]{64}$")],
            client: Annotated[S3Client, Depends(use_s3)],
        ) -> Response:
            content = await OpenWebuiModService.read_archive(client, kind, revision)
            return Response(
                content,
                media_type="application/zip",
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
            )

        return self

    def workers(self) -> Self:
        @self.router.put("/workers/{worker_id}", status_code=204)
        async def report_openwebui_mod_worker(
            worker_id: UUID,
            heartbeat: OpenWebuiModWorkerHeartbeat,
            redis: Annotated[Redis, Depends(use_redis)],
        ) -> Response:
            await OpenWebuiModWorkers.record(redis, worker_id, heartbeat)
            return Response(status_code=204)

        return self
