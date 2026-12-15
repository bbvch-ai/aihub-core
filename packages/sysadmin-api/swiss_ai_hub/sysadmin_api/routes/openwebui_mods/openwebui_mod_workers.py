import logging
import time
from typing import ClassVar
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_worker_heartbeat import (
    OpenWebuiModWorkerHeartbeat,
)
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_worker_state import OpenWebuiModWorkerState


class OpenWebuiModWorkers:
    PREFIX: ClassVar[str] = "openwebui:mods:workers:"
    TTL_SECONDS: ClassVar[int] = 15

    @classmethod
    async def record(cls, redis: Redis, worker_id: UUID, heartbeat: OpenWebuiModWorkerHeartbeat) -> None:
        state = OpenWebuiModWorkerState(**heartbeat.model_dump(), worker_id=worker_id, updated_at=time.time())
        await redis.set(f"{cls.PREFIX}{worker_id}", state.model_dump_json(), ex=cls.TTL_SECONDS)

    @classmethod
    async def list(cls, redis: Redis) -> list[OpenWebuiModWorkerState]:
        try:
            keys = list({key async for key in redis.scan_iter(match=f"{cls.PREFIX}*")})
            if not keys:
                return []
            values = await redis.mget(keys)
        except RedisError:
            logging.getLogger(__name__).warning("Open WebUI worker reports are unavailable", exc_info=True)
            return []
        states = [OpenWebuiModWorkerState.model_validate_json(value) for value in values if value is not None]
        return sorted(states, key=lambda state: (state.instance_id, state.pid, str(state.worker_id)))
