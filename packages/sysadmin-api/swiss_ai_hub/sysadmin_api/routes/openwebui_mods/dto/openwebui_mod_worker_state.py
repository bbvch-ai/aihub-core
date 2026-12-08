from uuid import UUID

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_worker_heartbeat import (
    OpenWebuiModWorkerHeartbeat,
)


class OpenWebuiModWorkerState(OpenWebuiModWorkerHeartbeat):
    worker_id: UUID
    updated_at: float
