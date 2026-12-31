"""Storing events must not hold up the API: agents ask it for their configuration while others send bursts of events."""

import asyncio
import threading
import time
from unittest.mock import MagicMock, patch

import pytest
from nats.aio.msg import Msg
from swiss_ai_hub.core.events.agent import ThoughtEvent
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.subscribers import AgentNCSubscriber
from swiss_ai_hub.core.topic_managers import AgentTopicManager
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.api.persistance.events.event_persister import EventPersister

SLOW_WRITE_SECONDS = 0.05
BURST = 10


def _topic() -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class="RAGAgent",
        agent_id="law",
        thread_id="thread",
        display_id="display",
        run_id="run",
        event_type="display_event",
        event_name="ThoughtEvent",
        event_id="event",
    )


class _SlowStore:
    def __init__(self) -> None:
        self.stored: list[str] = []
        self.threads: set[int] = set()

    def persist_event(self, event: ThoughtEvent, topic: AgentInstanceTopic) -> None:
        # The first write is the slowest, so writes running side by side would finish out of order.
        time.sleep(SLOW_WRITE_SECONDS if not self.stored else SLOW_WRITE_SECONDS / BURST)
        self.threads.add(threading.get_ident())
        self.stored.append(event.reasoning_content)


@pytest.fixture
def store():
    slow = _SlowStore()
    with patch.object(PersistedAgentEventEntity, "persist_event", slow.persist_event):
        yield slow


def _burst(persister: EventPersister) -> list[asyncio.Task[None]]:
    return [
        asyncio.create_task(persister.persist_agent_event(ThoughtEvent(reasoning_content=str(number)), _topic()))
        for number in range(BURST)
    ]


@pytest.mark.asyncio
async def test_the_event_loop_goes_on_while_the_database_hangs():
    database_is_back = threading.Event()
    persister = EventPersister()

    with patch.object(PersistedAgentEventEntity, "persist_event", lambda *_: database_is_back.wait(1)):
        writes = _burst(persister)
        await asyncio.sleep(0.05)
        still_waiting = [not write.done() for write in writes]
        database_is_back.set()
        await asyncio.gather(*writes)

    assert still_waiting == [True] * BURST


@pytest.mark.asyncio
async def test_events_are_stored_in_the_order_they_arrived(store: _SlowStore):
    await asyncio.gather(*_burst(EventPersister()))

    assert store.stored == [str(number) for number in range(BURST)]


@pytest.mark.asyncio
async def test_events_are_stored_on_one_thread_that_is_not_the_event_loops(store: _SlowStore):
    await asyncio.gather(*_burst(EventPersister()))

    assert len(store.threads - {threading.get_ident()}) == len(store.threads) == 1


@pytest.mark.asyncio
async def test_events_from_the_subscriber_are_stored_in_the_order_nats_delivered_them(store: _SlowStore):
    persister = EventPersister()
    subscriber = AgentNCSubscriber.for_all_agent_events(
        nc=MagicMock(), topic_manager=AgentTopicManager(), handler=persister.persist_agent_event, subscriber_name="test"
    )

    for number in range(BURST):
        event = ThoughtEvent(reasoning_content=str(number))
        await subscriber.message_handler(
            Msg(_client=MagicMock(), subject=_topic().to_subject(), data=event.model_dump_json().encode())
        )
    await asyncio.sleep(0)
    await persister.wait_until_stored()

    assert store.stored == [str(number) for number in range(BURST)]


@pytest.mark.asyncio
async def test_a_reader_can_wait_for_the_events_received_before_it(store: _SlowStore):
    persister = EventPersister()
    writes = _burst(persister)
    await asyncio.sleep(0)

    await persister.wait_until_stored()

    assert len(store.stored) == BURST
    await asyncio.gather(*writes)


@pytest.mark.asyncio
async def test_closing_stores_the_events_still_waiting(store: _SlowStore):
    persister = EventPersister()
    writes = _burst(persister)
    await asyncio.sleep(0)

    await persister.close()

    assert len(store.stored) == BURST
    await asyncio.gather(*writes)


@pytest.mark.asyncio
async def test_closing_says_how_many_events_a_kill_would_lose(caplog: pytest.LogCaptureFixture):
    database_is_back = threading.Event()
    persister = EventPersister()

    with (
        patch.object(PersistedAgentEventEntity, "persist_event", lambda *_: database_is_back.wait(5)),
        patch.object(EventPersister, "CLOSE_LOG_INTERVAL_SECONDS", 0.01),
    ):
        writes = _burst(persister)
        await asyncio.sleep(0)
        closing = asyncio.create_task(persister.close())
        await asyncio.sleep(0.1)
        reported = [record.getMessage() for record in caplog.records]
        database_is_back.set()
        await asyncio.gather(closing, *writes)

    assert len(reported) > 1
    assert all(f"{BURST} events are not stored yet" in message for message in reported)


@pytest.mark.asyncio
async def test_closing_after_every_event_is_stored_reports_nothing(store: _SlowStore, caplog: pytest.LogCaptureFixture):
    persister = EventPersister()
    await asyncio.gather(*_burst(persister))

    await persister.close()

    assert caplog.records == []


@pytest.mark.asyncio
async def test_a_failed_write_reaches_the_subscriber_and_does_not_stop_the_next(store: _SlowStore):
    persister = EventPersister()
    with (
        patch.object(PersistedAgentEventEntity, "persist_event", side_effect=ValueError("rejected")),
        pytest.raises(ValueError, match="rejected"),
    ):
        await persister.persist_agent_event(ThoughtEvent(reasoning_content="bad"), _topic())

    await persister.persist_agent_event(ThoughtEvent(reasoning_content="good"), _topic())

    assert store.stored == ["good"]
