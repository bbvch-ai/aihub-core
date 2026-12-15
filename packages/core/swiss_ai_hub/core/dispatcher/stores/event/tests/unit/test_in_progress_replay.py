"""The startup replay brings back only the runs still in progress, starting at the oldest one's start event.

Replaying the whole stream made NATS load all of it into memory whenever agents restarted (issue #2500).
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from nats.js.api import DeliverPolicy
from nats.js.errors import NotFoundError

from swiss_ai_hub.core.dispatcher.stores.event.in_progress_run_registry import InProgressRunRegistry
from swiss_ai_hub.core.dispatcher.stores.event.jet_stream_event_store import REPLAY_TAIL_MESSAGES, JetStreamEventStore
from swiss_ai_hub.core.dispatcher.stores.event.replayed_runs import ReplayedRuns
from swiss_ai_hub.core.dispatcher.stores.event.tests.unit.fake_redis import FakeRedis
from swiss_ai_hub.core.dispatcher.stores.step.step_store import StepStore
from swiss_ai_hub.core.events.agent.control.control_event import ControlEvent
from swiss_ai_hub.core.events.agent.control.start.start_event import StartEvent
from swiss_ai_hub.core.events.agent.control.stop.stop_event import StopEvent
from swiss_ai_hub.core.events.base_event import BaseEvent
from swiss_ai_hub.core.topic_managers.abstract_stream_topic_manager import AbstractStreamTopicManager

STREAM = "agent_Demo_stream"


def stored_message(run_id: str, event: BaseEvent, sequence: int) -> MagicMock:
    return MagicMock(
        subject=f"run.{run_id}.{event.event_name}",
        data=event.model_dump_json().encode(),
        metadata=MagicMock(sequence=MagicMock(stream=sequence)),
    )


def subscription_delivering(messages: list[MagicMock]) -> MagicMock:
    return MagicMock(
        fetch=AsyncMock(side_effect=[messages, []]),
        consumer_info=AsyncMock(return_value=MagicMock(num_pending=0)),
        unsubscribe=AsyncMock(),
    )


def topic_class() -> MagicMock:
    topic = MagicMock()
    topic.from_subject.side_effect = lambda subject: MagicMock(execution_context_id=subject.split(".")[1])
    return topic


@pytest.fixture
def redis() -> FakeRedis:
    """Redis of a deployment whose registry a full replay has already filled."""
    initialised = FakeRedis()
    initialised.values[f"{InProgressRunRegistry.INITIALISED_KEY_PREFIX}:{STREAM}"] = b"true"
    return initialised


@pytest.fixture
def registry(redis: FakeRedis) -> InProgressRunRegistry:
    return InProgressRunRegistry(redis, STREAM)


def js_with_stream(first_seq: int, last_seq: int, messages: list[MagicMock]) -> MagicMock:
    js = MagicMock()
    js.stream_info = AsyncMock(
        return_value=MagicMock(state=MagicMock(first_seq=first_seq, last_seq=last_seq, messages=last_seq))
    )
    js.subscribe = AsyncMock(return_value=MagicMock(unsubscribe=AsyncMock()))
    js.consumer_info = AsyncMock(side_effect=NotFoundError())
    js.add_consumer = AsyncMock()
    js.delete_consumer = AsyncMock()
    js.pull_subscribe = AsyncMock(return_value=subscription_delivering(messages))
    return js


def event_store_on(js: MagicMock, redis: FakeRedis) -> JetStreamEventStore:
    topic_manager = MagicMock(spec=AbstractStreamTopicManager)
    topic_manager.get_stream.return_value = (STREAM, "agent.Demo.>")
    topic_manager.get_subject_for_all_control_events.return_value = "agent.Demo.control"
    topic_manager.get_subject_for_control_events_of_execution_context.side_effect = lambda run: f"run.{run}.control"
    return JetStreamEventStore(nc=MagicMock(), js=js, topic_manager=topic_manager, topic=topic_class(), redis=redis)


def replay_start(js: MagicMock) -> int:
    config = js.add_consumer.call_args.kwargs["config"]
    assert config.deliver_policy == DeliverPolicy.BY_START_SEQUENCE
    return config.opt_start_seq


class TestInProgressRunRegistry:
    @pytest.mark.asyncio
    async def test_keeps_the_lowest_start_sequence_any_process_recorded(self, registry: InProgressRunRegistry) -> None:
        await registry.record("run-a", 40)
        await registry.record("run-a", 12)
        await registry.record("run-a", 30)

        assert await registry.in_progress() == {"run-a": 12}

    @pytest.mark.asyncio
    async def test_forgets_ended_runs(self, registry: InProgressRunRegistry) -> None:
        await registry.record("run-a", 1)
        await registry.record("run-b", 2)

        await registry.forget("run-a")

        assert await registry.in_progress() == {"run-b": 2}


class TestReplayedRuns:
    def test_runs_that_ended_or_began_before_the_replay_are_finished(self) -> None:
        replayed = ReplayedRuns()
        start, stop, step = StartEvent(), StopEvent(), ControlEvent()
        start._jetstream_sequence = 5
        replayed.observe("ended", start)
        replayed.observe("ended", stop)
        replayed.observe("began-earlier", step)
        replayed.observe("recorded", step)
        replayed.observe("started", start)

        assert replayed.finished(in_progress={"recorded", "ended"}) == {"ended", "began-earlier"}
        assert replayed.started_unrecorded(recorded=set()) == {"started": 5}


class TestReplayStart:
    @pytest.mark.asyncio
    async def test_live_subscription_delivers_only_new_events(self, redis: FakeRedis) -> None:
        js = js_with_stream(1, 50, [])

        await event_store_on(js, redis).start()

        assert js.subscribe.call_args.kwargs["deliver_policy"] == DeliverPolicy.NEW

    @pytest.mark.asyncio
    async def test_a_run_that_started_long_ago_does_not_move_the_replay_back(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        """An abandoned extraction form or a run stranded by a killed pod would otherwise pin every replay near the
        start of the stream until its start event expires."""
        last_seq = 100_000
        await registry.record("old-run", 1_200)
        await registry.record("newer-run", 90_000)
        js = js_with_stream(1, last_seq, [])

        await event_store_on(js, redis).start()

        assert replay_start(js) == last_seq - REPLAY_TAIL_MESSAGES + 1

    @pytest.mark.asyncio
    async def test_without_runs_in_progress_only_the_tail_is_replayed(self, redis: FakeRedis) -> None:
        last_seq = 100_000
        js = js_with_stream(1, last_seq, [])

        await event_store_on(js, redis).start()

        assert replay_start(js) == last_seq - REPLAY_TAIL_MESSAGES + 1

    @pytest.mark.asyncio
    async def test_an_empty_stream_is_not_replayed(self, redis: FakeRedis) -> None:
        js = js_with_stream(0, 0, [])
        store = event_store_on(js, redis)

        await store.start()

        js.add_consumer.assert_not_called()
        assert store.is_initialized

    @pytest.mark.asyncio
    async def test_runs_whose_start_event_expired_are_forgotten(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        await registry.record("expired-run", 3)
        js = js_with_stream(20_000, 40_000, [])

        await event_store_on(js, redis).start()

        assert await registry.in_progress() == {}
        assert replay_start(js) == 40_000 - REPLAY_TAIL_MESSAGES + 1


class TestReplayKeepsOnlyRunsInProgress:
    @pytest.mark.asyncio
    async def test_a_run_in_progress_keeps_all_its_events_across_a_restart(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        start, step = StartEvent(), ControlEvent()
        await registry.record("open-run", 10)
        js = js_with_stream(1, 20, [stored_message("open-run", start, 10), stored_message("open-run", step, 11)])
        store = event_store_on(js, redis)

        await store.start()

        events = await store.get_events_of_multiple_types("open-run", ["StartEvent", "ControlEvent"])
        assert [event.event_id for event in events["StartEvent"]] == [start.event_id]
        assert [event.event_id for event in events["ControlEvent"]] == [step.event_id]

    @pytest.mark.asyncio
    async def test_events_of_finished_runs_are_not_kept(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        await registry.record("open-run", 4)
        js = js_with_stream(
            1,
            20,
            [
                stored_message("began-earlier", ControlEvent(), 3),
                stored_message("open-run", StartEvent(), 4),
                stored_message("ended-run", StartEvent(), 5),
                stored_message("ended-run", StopEvent(), 6),
            ],
        )
        store = event_store_on(js, redis)

        await store.start()

        assert set(store.execution_context_stores.keys()) == {"open-run"}

    @pytest.mark.asyncio
    async def test_the_registry_is_healed_from_what_the_replay_saw(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        """A run that ended without being forgotten would pin every later replay to its start; a run that
        started while no process recorded it would lose its history at the next restart."""
        await registry.record("ended-unforgotten", 2)
        js = js_with_stream(
            1,
            20,
            [
                stored_message("ended-unforgotten", StartEvent(), 2),
                stored_message("ended-unforgotten", StopEvent(), 3),
                stored_message("started-unrecorded", StartEvent(), 7),
            ],
        )

        await event_store_on(js, redis).start()

        assert await registry.in_progress() == {"started-unrecorded": 7}


class TestRunLifecycleInRegistry:
    @pytest.mark.asyncio
    async def test_a_start_event_received_live_is_recorded(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        store = event_store_on(js_with_stream(1, 20, []), redis)
        await store.start()
        message = stored_message("new-run", StartEvent(), 21)
        message.ack = AsyncMock()

        await store._handle_new_event(message)

        assert await registry.in_progress() == {"new-run": 21}

    @pytest.mark.asyncio
    async def test_teardown_forgets_the_run(self, redis: FakeRedis, registry: InProgressRunRegistry) -> None:
        store = event_store_on(js_with_stream(1, 20, []), redis)
        await registry.record("run", 5)

        await store.delete_all("run")

        assert await registry.in_progress() == {}

    @pytest.mark.asyncio
    async def test_a_handled_event_the_subscription_never_delivers_is_stored_directly(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        """A start event published while no process ran, and further back than the replayed tail, reaches this
        process only through the work queue. Waiting for the subscription would leave its run without it."""
        store = event_store_on(js_with_stream(1, 20, []), redis)
        start = StartEvent()
        start._jetstream_sequence = 3

        assert await store.ensure_event_stored("late-run", start, timeout=0.01) is False

        events = await store.get_events_of_type("late-run", "StartEvent")
        assert [event.event_id for event in events] == [start.event_id]
        assert await registry.in_progress() == {"late-run": 3}


class TestRegistryNotYetFilled:
    @pytest.mark.asyncio
    async def test_the_first_start_replays_the_whole_stream_and_records_the_runs_in_progress(self) -> None:
        """Runs already in progress when the registry is introduced, or after Redis lost it, are known to no one.
        Replaying only the tail would drop them for good."""
        fresh_redis = FakeRedis()
        registry = InProgressRunRegistry(fresh_redis, STREAM)
        js = js_with_stream(
            1,
            100_000,
            [
                stored_message("waiting-for-an-answer", StartEvent(), 3),
                stored_message("finished-run", StartEvent(), 4),
                stored_message("finished-run", StopEvent(), 5),
            ],
        )
        store = event_store_on(js, fresh_redis)

        await store.start()

        assert replay_start(js) == 1
        assert set(store.execution_context_stores.keys()) == {"waiting-for-an-answer"}
        assert await registry.in_progress() == {"waiting-for-an-answer": 3}
        assert await registry.is_initialised()

    @pytest.mark.asyncio
    async def test_an_empty_stream_marks_the_registry_as_filled(self) -> None:
        fresh_redis = FakeRedis()

        await event_store_on(js_with_stream(0, 0, []), fresh_redis).start()

        assert await InProgressRunRegistry(fresh_redis, STREAM).is_initialised()


class TestTornDownRuns:
    @pytest.mark.asyncio
    async def test_a_start_event_redelivered_after_teardown_is_not_recorded(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        store = event_store_on(js_with_stream(1, 20, []), redis)
        await StepStore(redis).mark_execution_context_as_completed("finished-run")
        start = StartEvent()
        start._jetstream_sequence = 4

        await store.ensure_event_stored("finished-run", start, timeout=0.01)

        assert await registry.in_progress() == {}

    @pytest.mark.asyncio
    async def test_torn_down_runs_in_the_registry_do_not_hold_back_the_replay(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        """A crashed process walkthrough is marked but never deleted, so it stays recorded until a start notices."""
        last_seq = 100_000
        await registry.record("crashed-walkthrough", 7)
        await StepStore(redis).mark_execution_context_as_crashed("crashed-walkthrough")
        js = js_with_stream(1, last_seq, [])

        await event_store_on(js, redis).start()

        assert replay_start(js) == last_seq - REPLAY_TAIL_MESSAGES + 1
        assert await registry.in_progress() == {}


class TestEarlierRunsLoadedOnDemand:
    @pytest.mark.asyncio
    async def test_a_run_that_started_before_the_replay_is_loaded_alone_when_its_next_event_arrives(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        last_seq = 100_000
        start, form_request, answer = StartEvent(), ControlEvent(), ControlEvent()
        await registry.record("waiting-for-a-form", 1_200)
        js = js_with_stream(1, last_seq, [])
        js.pull_subscribe = AsyncMock(
            side_effect=[
                subscription_delivering([]),
                subscription_delivering(
                    [
                        stored_message("waiting-for-a-form", start, 1_200),
                        stored_message("waiting-for-a-form", form_request, 1_201),
                    ]
                ),
            ]
        )
        store = event_store_on(js, redis)
        await store.start()
        answer._jetstream_sequence = last_seq + 1
        store._add_event_to_store("waiting-for-a-form", answer)

        await store.ensure_event_stored("waiting-for-a-form", answer)

        run_consumer = js.add_consumer.call_args_list[1].kwargs["config"]
        assert run_consumer.filter_subject == "run.waiting-for-a-form.control"
        assert run_consumer.deliver_policy == DeliverPolicy.BY_START_SEQUENCE
        assert run_consumer.opt_start_seq == 1_200
        events = await store.get_events_of_multiple_types("waiting-for-a-form", ["StartEvent", "ControlEvent"])
        assert [event.event_id for event in events["StartEvent"]] == [start.event_id]
        assert {event.event_id for event in events["ControlEvent"]} == {form_request.event_id, answer.event_id}

    @pytest.mark.asyncio
    async def test_a_run_is_loaded_only_once(self, redis: FakeRedis, registry: InProgressRunRegistry) -> None:
        await registry.record("waiting-for-a-form", 1_200)
        js = js_with_stream(1, 100_000, [])
        js.pull_subscribe = AsyncMock(side_effect=[subscription_delivering([]), subscription_delivering([])])
        store = event_store_on(js, redis)
        await store.start()
        first, second = ControlEvent(), ControlEvent()
        for event in (first, second):
            store._add_event_to_store("waiting-for-a-form", event)

        await store.ensure_event_stored("waiting-for-a-form", first)
        await store.ensure_event_stored("waiting-for-a-form", second)

        assert js.add_consumer.call_count == 2

    @pytest.mark.asyncio
    async def test_the_partial_history_the_tail_brought_back_is_dropped_until_the_run_is_loaded(
        self, redis: FakeRedis, registry: InProgressRunRegistry
    ) -> None:
        last_seq = 100_000
        await registry.record("waiting-for-a-form", 1_200)
        await registry.record("ended-in-the-tail", 1_300)
        js = js_with_stream(
            1,
            last_seq,
            [
                stored_message("waiting-for-a-form", ControlEvent(), last_seq - 5),
                stored_message("ended-in-the-tail", StopEvent(), last_seq - 4),
            ],
        )
        store = event_store_on(js, redis)

        await store.start()

        assert "waiting-for-a-form" not in store.execution_context_stores
        assert await registry.in_progress() == {"waiting-for-a-form": 1_200}
        assert store._earlier_runs._awaiting == {"waiting-for-a-form": 1_200}

    @pytest.mark.asyncio
    async def test_teardown_stops_waiting_for_the_run(self, redis: FakeRedis, registry: InProgressRunRegistry) -> None:
        await registry.record("abandoned", 1_200)
        store = event_store_on(js_with_stream(1, 100_000, []), redis)
        await store.start()

        await store.delete_all("abandoned")

        assert store._earlier_runs._awaiting == {}
