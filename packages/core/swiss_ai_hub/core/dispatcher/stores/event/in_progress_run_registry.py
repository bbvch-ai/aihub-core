import logging
from typing import Annotated

from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class InProgressRunRegistry:
    """
    The runs of one stream that have started and not yet been torn down, each with the stream sequence of its
    start event.

    Every process of an agent or process class shares it through Redis, so a starting process can replay its
    event store from the oldest run still in progress instead of from the beginning of the stream. Serving a
    replay from the beginning made NATS load the whole stream into memory on every restart.
    """

    KEY_PREFIX = "event_store_in_progress_runs"
    INITIALISED_KEY_PREFIX = "event_store_in_progress_runs_initialised"

    def __init__(
        self,
        redis: Annotated[Redis, "Redis shared by every process of the class"],
        stream_name: Annotated[str, "JetStream stream the runs' events are stored in"],
    ):
        self.redis = redis
        self.key = f"{self.KEY_PREFIX}:{stream_name}"
        self.initialised_key = f"{self.INITIALISED_KEY_PREFIX}:{stream_name}"

    async def is_initialised(self) -> bool:
        """
        An empty registry means no run is in progress only once a full replay has filled it. Before that, on the
        first start after the registry was introduced or after Redis lost its data, the runs in progress are unknown.
        """
        return bool(await self.redis.exists(self.initialised_key))

    async def mark_initialised(self) -> None:
        await self.redis.set(self.initialised_key, b"true")

    async def record(
        self,
        execution_context_id: Annotated[str, "Run that started"],
        start_sequence: Annotated[int, "Stream sequence of the run's start event"],
    ) -> None:
        """Every process that sees a start event records it, so only the lowest sequence is kept (`LT`)."""
        await self.redis.zadd(self.key, {execution_context_id: start_sequence}, lt=True)

    async def forget(self, *execution_context_ids: Annotated[str, "Runs that ended"]) -> None:
        if execution_context_ids:
            await self.redis.zrem(self.key, *execution_context_ids)

    async def in_progress(self) -> dict[str, int]:
        """The runs in progress, by the stream sequence of their start event."""
        entries = await self.redis.zrange(self.key, 0, -1, withscores=True)
        return {self._decoded(execution_context_id): int(sequence) for execution_context_id, sequence in entries}

    @staticmethod
    def _decoded(value: bytes | str) -> str:
        return value.decode() if isinstance(value, bytes) else value
