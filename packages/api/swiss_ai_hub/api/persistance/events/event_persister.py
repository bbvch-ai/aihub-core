import asyncio
import contextvars
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import ClassVar

from swiss_ai_hub.core.events import BaseEvent
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.persisted_process_event_entity import PersistedProcessEventEntity
from swiss_ai_hub.core.topics.agents import AgentInstanceTopic
from swiss_ai_hub.core.topics.process import ProcessInstanceTopic

logger = logging.getLogger(__name__)


class EventPersister:
    """
    A utility class for persisting events received from NATS/JetStream into a MongoDB database.
    In an event-driven architecture, it's often necessary to retain a historical log of events for
    auditing, analytics, or debugging. `EventPersister` encapsulates the logic of converting raw
    event data and associated topic details into a stored entity, ensuring a clean separation of
    concerns between event handling and data persistence.

    Every event of every agent passes through here, and the writes block, so they run on a thread of their own: on the
    event loop a burst of events held up all else the API does, and agents waiting for their configuration gave up.
    One thread, so events are stored in the order they arrived and a stored stop event has its run's events before it.

    The queue has no limit: events wait in memory for a slow database. A limit would have to drop events, which are the
    only record of a conversation. An event whose write fails is not written again.
    """

    CLOSE_LOG_INTERVAL_SECONDS: ClassVar[float] = 1.0

    def __init__(self) -> None:
        self._unstored_events = 0
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="event-persister")

    async def persist_agent_event(self, event: BaseEvent, topic: AgentInstanceTopic) -> None:
        """Persist the given agent event along with its topic metadata into MongoDB."""
        await self._store_event(partial(PersistedAgentEventEntity.persist_event, event, topic))

    async def persist_process_event(self, event: BaseEvent, topic: ProcessInstanceTopic) -> None:
        """Persist the given process event along with its topic metadata into MongoDB."""
        await self._store_event(partial(PersistedProcessEventEntity.persist_event, event, topic))

    async def wait_until_stored(self) -> None:
        """Waits until the events received so far are stored, for a reader that must not miss them."""
        await self._write(lambda: None)

    async def close(self) -> None:
        """Waits until every event received so far is stored. Call it before disconnecting from the database.

        There is no time limit: whoever stops the process decides how long it may take, and giving up earlier would lose
        events that could still be stored. The log says how many are left, so a kill does not lose them unnoticed.
        """
        closing = asyncio.create_task(asyncio.to_thread(self._writer.shutdown, wait=True))
        while not closing.done():
            if self._unstored_events:
                logger.warning(
                    f"Shutting down, {self._unstored_events} events are not stored yet and are lost if the process is "
                    "killed now"
                )
            await asyncio.wait({closing}, timeout=self.CLOSE_LOG_INTERVAL_SECONDS)
        await closing

    async def _store_event(self, store: Callable[[], None]) -> None:
        self._unstored_events += 1
        try:
            await self._write(store)
        finally:
            self._unstored_events -= 1

    async def _write(self, store: Callable[[], None]) -> None:
        # The context carries the trace, which a thread does not inherit.
        await asyncio.get_running_loop().run_in_executor(self._writer, contextvars.copy_context().run, store)
