import asyncio
import logging
import uuid
from typing import Annotated

from nats.js import JetStreamContext
from nats.js.api import AckPolicy, DeliverPolicy

from swiss_ai_hub.core.events.base_event import BaseEvent
from swiss_ai_hub.core.polling.js_poller import JSPoller
from swiss_ai_hub.core.topic_managers.abstract_stream_topic_manager import AbstractStreamTopicManager

logger = logging.getLogger(__name__)

# A consumer reading one run lives for a second or so; the server reaps it if the process dies first.
RUN_CONSUMER_INACTIVE_THRESHOLD_SECONDS = 5 * 60


class EarlierRunLoader:
    """
    Loads, on demand, the history of runs in progress that started before the event store's startup replay.

    Such a run may wait for weeks (an unanswered form) or never continue (stranded by a killed pod). Replaying
    from its start would make NATS load nearly the whole stream on every restart, so it is loaded alone when its
    next event arrives, through a consumer filtered to its own subject. NATS finds those messages through its
    subject index, which costs a few MiB however far back the run started.
    """

    def __init__(
        self,
        js: Annotated[JetStreamContext, "JetStream context of the event store"],
        stream_name: Annotated[str, "Stream holding the runs' events"],
        topic_manager: Annotated[AbstractStreamTopicManager, "Builds the subject of one run's control events"],
    ):
        self.js = js
        self.stream_name = stream_name
        self.topic_manager = topic_manager
        self._awaiting: dict[str, int] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def expect(self, runs: Annotated[dict[str, int], "Runs to load on demand, by the sequence of their start event"]):
        self._awaiting.update(runs)

    def forget(self, execution_context_id: Annotated[str, "Run that ended"]) -> None:
        self._awaiting.pop(execution_context_id, None)

    async def load_if_awaited(
        self, execution_context_id: Annotated[str, "Run an event arrived for"]
    ) -> list[BaseEvent]:
        """
        The run's control events, each carrying its stream sequence, the first time an event of an awaited run
        arrives; nothing otherwise. A failed load leaves the run awaited, so its next event tries again.
        """
        if execution_context_id not in self._awaiting:
            return []
        lock = self._locks.setdefault(execution_context_id, asyncio.Lock())
        async with lock:
            start_sequence = self._awaiting.get(execution_context_id)
            if start_sequence is None:
                return []
            events = await self._read(execution_context_id, start_sequence)
            self._awaiting.pop(execution_context_id, None)
        self._locks.pop(execution_context_id, None)
        logger.info(f"Loaded {len(events)} events of run {execution_context_id} from sequence {start_sequence}")
        return events

    async def _read(self, execution_context_id: str, start_sequence: int) -> list[BaseEvent]:
        subject = self.topic_manager.get_subject_for_control_events_of_execution_context(execution_context_id)
        consumer_name = f"event-store-run-{uuid.uuid4().hex}"
        poller = JSPoller(js=self.js, stream_name=self.stream_name, stream_subject=subject, consumer_name=consumer_name)
        await poller.ensure_consumer_exists(
            deliver_policy=DeliverPolicy.BY_START_SEQUENCE,
            opt_start_seq=start_sequence,
            ack_policy=AckPolicy.NONE,
            filter_subject=subject,
            inactive_threshold=RUN_CONSUMER_INACTIVE_THRESHOLD_SECONDS,
        )
        events = []
        try:
            async for polled_msg in poller.replay(batch_size=100, timeout=1.0):
                event = polled_msg.event
                event._jetstream_sequence = polled_msg.sequence
                events.append(event)
        finally:
            try:
                await self.js.delete_consumer(self.stream_name, consumer_name)
            except Exception as e:
                logger.warning(f"Error deleting run consumer {consumer_name}: {e}")
        return events
