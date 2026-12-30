import asyncio
import logging
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from swiss_ai_hub.core.events.agent.control.start.cron_start_event import CronStartEvent
from swiss_ai_hub.core.events.agent.user.user_message_event import UserMessageEvent
from swiss_ai_hub.core.persistence.scheduling.schedule_actor import ScheduleActor
from swiss_ai_hub.core.persistence.scheduling.schedule_block_reason import ScheduleBlockReason
from swiss_ai_hub.core.persistence.scheduling.schedule_kind import ScheduleKind
from swiss_ai_hub.core.persistence.scheduling.schedule_run_outcome import ScheduleRunOutcome
from swiss_ai_hub.core.scheduling.cron_schedule import CronSchedule
from swiss_ai_hub.core.scheduling.cron_scheduler import (
    _MAX_CLAMPED_OCCURRENCES_COUNTED,
    CronScheduler,
    _SchedulableSnapshot,
    _TickReport,
)
from swiss_ai_hub.core.scheduling.scheduler_settings import SchedulerSettings
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

_MODULE = "swiss_ai_hub.core.scheduling.cron_scheduler"
_NOW = datetime(2026, 8, 11, 12, 0, 30, tzinfo=UTC)
_HOURLY = {"minute": "0", "hour": "*", "day_of_month": "*", "month": "*", "day_of_week": "*", "timezone": "UTC"}
_EVERY_FIVE_MINUTES = {**_HOURLY, "minute": "*/5"}
# AgentClassEntity.last_discovered is stored naive *local* time, so a fixture standing in for a freshly
# discovered class has to be built in the host's zone — not by stripping tzinfo off a UTC value, which is
# the mistake this suite previously encoded.
_LOCAL_NOW = _NOW.astimezone().replace(tzinfo=None)
# Where the completed discovery rounds put the online cut-off; classes stamped before it read offline.
_ONLINE_THRESHOLD = _LOCAL_NOW - timedelta(minutes=5)


# Long before every window these tests use, so the floor only matters where a test sets it.
_LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


def _schedule(
    agent_class: str = "CronDemoAgent",
    agent_id: str = "demo",
    schedule: dict = _HOURLY,
    *,
    schedule_id: str | None = None,
    effective_since: datetime = _LONG_AGO,
    thread_id: str = "thread-1",
):
    """A stored schedule as `ScheduleEntity.find_active` returns it; its id defaults to one per profile."""

    def parsed_cron() -> CronSchedule | None:
        try:
            return CronSchedule.model_validate(schedule)
        except ValidationError:
            return None

    return SimpleNamespace(
        id=schedule_id or f"s-{agent_id}",
        kind=ScheduleKind.SYSTEM,
        name="Scheduled runs",
        agent_class=agent_class,
        agent_id=agent_id,
        cron=schedule,
        effective_since=effective_since,
        thread_id=thread_id,
        parsed_cron=parsed_cron,
    )


def _agent_class(agent_class: str = "CronDemoAgent", last_discovered: datetime | None = None):
    """A discovered class, online by default. Pass an older `last_discovered` to make it offline."""
    return SimpleNamespace(
        agent_class=agent_class,
        last_discovered=_LOCAL_NOW if last_discovered is None else last_discovered,
        runs_schedules_of=lambda kind: kind == ScheduleKind.SYSTEM,
    )


def _snapshot(online: list | None = None) -> _SchedulableSnapshot:
    return _SchedulableSnapshot(online=online or [])


def _offline_agent_class(agent_class: str = "CronDemoAgent"):
    return _agent_class(agent_class, last_discovered=_LOCAL_NOW - timedelta(hours=2))


@pytest.fixture
def distributor() -> MagicMock:
    distributor = MagicMock()
    distributor.distribute_event = AsyncMock()
    return distributor


@pytest.fixture
def service(distributor: MagicMock) -> CronScheduler:
    return CronScheduler(redis=MagicMock(), external_agent_event_distributor=distributor)


@asynccontextmanager
async def _leadership(is_leader: bool):
    yield is_leader


async def _run_tick(
    service: CronScheduler,
    *,
    is_leader: bool = True,
    watermark: datetime | None = datetime(2026, 8, 11, 11, 30, tzinfo=UTC),
    claimed: bool = True,
    schedules: list | None = None,
    schedulable: bool = True,
    agent_classes: list | None = None,
    claim_retention: bool = False,
    missing_profiles: frozenset[tuple[str, str]] = frozenset(),
    record_run: AsyncMock | None = None,
    all_thread_ids: list[str] | None = None,
) -> MagicMock:
    """Runs one tick with everything it reaches out to patched, returning the thread-resolution mock.

    Only the persistence reads and writes, leadership, and the distributor are faked; the online/offline
    split and the cron parsing inside the snapshot stay real, since that is where the tick's decisions are
    made. Every schedule's profile exists unless named in `missing_profiles`.
    """
    service._store.leadership = lambda: _leadership(is_leader)
    service._store.get_watermark = AsyncMock(return_value=watermark)
    service._store.set_watermark = AsyncMock()
    service._store.claim_occurrence = AsyncMock(return_value=claimed)
    service._store.claim_retention_window = AsyncMock(return_value=claim_retention)

    classes = (agent_classes if agent_classes is not None else [_agent_class()]) if schedulable else []
    stored = schedules if schedules is not None else [_schedule()]

    async def find_for_instances(pairs: set[tuple[str, str]]) -> dict:
        return {pair: SimpleNamespace() for pair in pairs if pair not in missing_profiles}

    with (
        patch(f"{_MODULE}.datetime", **{"now.return_value": _NOW}),
        patch(f"{_MODULE}.AgentClassEntity.get_all_runnable_by_schedules", return_value=classes),
        patch(f"{_MODULE}.AgentClassEntity.online_threshold", return_value=_ONLINE_THRESHOLD),
        patch(f"{_MODULE}.ScheduleEntity.find_active", return_value=stored),
        patch(
            f"{_MODULE}.ScheduleEntity.all_thread_ids",
            return_value=all_thread_ids if all_thread_ids is not None else [s.thread_id for s in stored],
        ),
        patch(f"{_MODULE}.ScheduleEntity.record_run", new=record_run or AsyncMock()),
        patch(f"{_MODULE}.AgentConfigEntityDocument.find_for_instances", side_effect=find_for_instances),
        patch(f"{_MODULE}.ThreadEntity.get_or_create_thread_with_id") as scheduled_thread,
    ):
        scheduled_thread.return_value = SimpleNamespace(id="thread-1")
        await service._tick()
        return scheduled_thread


class TestLeadership:
    @pytest.mark.asyncio
    async def test_non_leader_fires_nothing(self, service: CronScheduler, distributor: MagicMock) -> None:
        await _run_tick(service, is_leader=False)

        distributor.distribute_event.assert_not_awaited()
        service._store.set_watermark.assert_not_awaited()


class TestColdStart:
    @pytest.mark.asyncio
    async def test_adopts_the_current_time_without_firing(self, service: CronScheduler, distributor: MagicMock) -> None:
        """Without this, the first tick would replay every occurrence a schedule ever had."""
        await _run_tick(service, watermark=None)

        distributor.distribute_event.assert_not_awaited()
        service._store.set_watermark.assert_awaited_once_with(_NOW)


class TestFiring:
    @pytest.mark.asyncio
    async def test_fires_the_due_occurrence(self, service: CronScheduler, distributor: MagicMock) -> None:
        await _run_tick(service)

        distributor.distribute_event.assert_awaited_once()
        external_event = distributor.distribute_event.call_args[0][0]
        assert isinstance(external_event.event, CronStartEvent)
        assert external_event.event.scheduled_for == datetime(2026, 8, 11, 12, tzinfo=UTC)

    @pytest.mark.asyncio
    async def test_fires_as_a_system_run_without_a_user(self, service: CronScheduler, distributor: MagicMock) -> None:
        """A user on the run would let it be mistaken for user-initiated and would imply an
        execution identity that scheduled runs deliberately do not have."""
        await _run_tick(service)

        assert distributor.distribute_event.call_args.kwargs["user"] is None
        assert distributor.distribute_event.call_args[0][0].event.user is None

    @pytest.mark.asyncio
    async def test_targets_the_scheduled_agent(self, service: CronScheduler, distributor: MagicMock) -> None:
        await _run_tick(service)

        target = distributor.distribute_event.call_args.kwargs["target_agent"]
        assert (target.agent_class, target.agent_id) == ("CronDemoAgent", "demo")

    @pytest.mark.asyncio
    async def test_fires_into_the_thread_stored_on_the_schedule(self, service: CronScheduler) -> None:
        """One thread per schedule, not per occurrence: a five-minute schedule would otherwise leave
        ~105k single-run threads a year with nothing to clean them up. Membership is #1582's concern;
        the thread this resolves to still has none."""
        scheduled_thread = await _run_tick(service, schedules=[_schedule(thread_id="thread-of-schedule")])

        _, thread_id, agent, members = scheduled_thread.call_args[0]
        assert thread_id == "thread-of-schedule"
        assert (agent.agent_class, agent.agent_id) == ("CronDemoAgent", "demo")
        assert members == []

    @pytest.mark.asyncio
    async def test_names_the_schedule_on_the_start_event(self, service: CronScheduler, distributor: MagicMock) -> None:
        await _run_tick(service)

        assert distributor.distribute_event.call_args[0][0].event.schedule_id == "s-demo"

    @pytest.mark.asyncio
    async def test_records_a_started_run(self, service: CronScheduler) -> None:
        record_run = AsyncMock()

        await _run_tick(service, record_run=record_run)

        record_run.assert_awaited_once_with(
            "s-demo", datetime(2026, 8, 11, 12, tzinfo=UTC), ScheduleRunOutcome.STARTED, None
        )

    @pytest.mark.asyncio
    async def test_advances_the_watermark(self, service: CronScheduler) -> None:
        await _run_tick(service)

        service._store.set_watermark.assert_awaited_once_with(_NOW)


class TestEffectiveSince:
    """What makes resuming a paused schedule not fire the runs it missed (AC4): nothing at or before
    `effective_since` fires, even inside the tick's window."""

    @pytest.mark.asyncio
    async def test_an_occurrence_before_a_resume_does_not_fire(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        resumed = _schedule(effective_since=datetime(2026, 8, 11, 12, 0, 10, tzinfo=UTC))

        await _run_tick(service, schedules=[resumed])

        distributor.distribute_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_occurrence_at_the_instant_of_the_resume_does_not_fire(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """The floor is exclusive, like the window's own start."""
        await _run_tick(service, schedules=[_schedule(effective_since=datetime(2026, 8, 11, 12, tzinfo=UTC))])

        distributor.distribute_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_occurrence_after_the_resume_fires(self, service: CronScheduler, distributor: MagicMock) -> None:
        resumed = _schedule(effective_since=datetime(2026, 8, 11, 11, 59, tzinfo=UTC))

        await _run_tick(service, schedules=[resumed])

        distributor.distribute_event.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_floor_before_the_window_changes_nothing(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """A migrated schedule's floor sits a catch-up window before the upgrade, so it never limits a tick."""
        migrated = _schedule(effective_since=_NOW - timedelta(minutes=15))

        await _run_tick(service, schedules=[migrated], watermark=_NOW - timedelta(minutes=10))

        distributor.distribute_event.assert_awaited_once()


class TestExactlyOnce:
    @pytest.mark.asyncio
    async def test_skips_an_occurrence_another_replica_claimed(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        await _run_tick(service, claimed=False)

        distributor.distribute_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_claims_before_firing(self, service: CronScheduler) -> None:
        await _run_tick(service)

        service._store.claim_occurrence.assert_awaited_once_with("s-demo", datetime(2026, 8, 11, 12, tzinfo=UTC))

    @pytest.mark.asyncio
    async def test_two_schedules_of_one_profile_due_together_both_fire(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """Claims are keyed per schedule; keyed per profile, the second would lose the claim and never run."""
        await _run_tick(
            service, schedules=[_schedule(schedule_id="morning"), _schedule(schedule_id="report", thread_id="t2")]
        )

        claimed = {call.args[0] for call in service._store.claim_occurrence.await_args_list}
        assert claimed == {"morning", "report"}
        assert distributor.distribute_event.await_count == 2


class TestPublishFailureIsolation:
    """A publish that raises used to propagate out of the whole tick, taking every other schedule with it."""

    @pytest.mark.asyncio
    async def test_a_failing_publish_does_not_starve_the_other_schedules(
        self, service: CronScheduler, distributor: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Same rationale as a malformed schedule: the loop over schedules is shared, so an uncaught failure
        aborts the window before the watermark advances and every later tick rediscovers the same row."""

        async def fail_only_for_broken(_event, *, user, target_agent):
            if target_agent.agent_id == "broken":
                raise RuntimeError("NATS unavailable")

        distributor.distribute_event.side_effect = fail_only_for_broken

        with caplog.at_level(logging.ERROR):
            await _run_tick(service, schedules=[_schedule(agent_id="broken"), _schedule(agent_id="healthy")])

        attempted = {call.kwargs["target_agent"].agent_id for call in distributor.distribute_event.call_args_list}
        assert attempted == {"broken", "healthy"}
        assert "Failed to start scheduled run of schedule s-broken for CronDemoAgent/broken" in caplog.text

    @pytest.mark.asyncio
    async def test_records_a_run_that_failed_to_start(self, service: CronScheduler, distributor: MagicMock) -> None:
        """The page shows it; the occurrence is still not retried."""
        distributor.distribute_event.side_effect = RuntimeError("NATS unavailable")
        record_run = AsyncMock()

        await _run_tick(service, record_run=record_run)

        record_run.assert_awaited_once_with(
            "s-demo", datetime(2026, 8, 11, 12, tzinfo=UTC), ScheduleRunOutcome.FAILED_TO_START, None
        )

    @pytest.mark.asyncio
    async def test_a_failing_last_run_write_does_not_starve_the_other_schedules(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """The run already started; only the page's last-run column is lost, never another schedule's run."""
        record_run = AsyncMock(side_effect=RuntimeError("Mongo unavailable"))

        await _run_tick(service, schedules=[_schedule(agent_id="a"), _schedule(agent_id="b")], record_run=record_run)

        assert distributor.distribute_event.await_count == 2
        service._store.set_watermark.assert_awaited_once_with(_NOW)

    @pytest.mark.asyncio
    async def test_a_failing_publish_still_advances_the_watermark(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """Leaving the watermark behind would replay the whole window on the next tick."""
        distributor.distribute_event.side_effect = RuntimeError("NATS unavailable")

        await _run_tick(service, schedules=[_schedule(agent_id="broken")])

        service._store.set_watermark.assert_awaited_once_with(_NOW)

    @pytest.mark.asyncio
    async def test_a_failure_does_not_stop_later_occurrences_of_the_same_schedule(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """The guard sits inside the per-occurrence loop, not around it.

        Schedule-level isolation comes from the caller's loop, so it survives the guard being hoisted to
        wrap this whole method — which is exactly the "simplification" someone would reach for. Only a
        schedule with several due occurrences pins where the guard actually belongs.
        """
        distributor.distribute_event.side_effect = [RuntimeError("NATS unavailable"), None, None]

        # A */5 schedule over the clamped 15-minute catch-up window: three occurrences, one schedule.
        await _run_tick(service, schedules=[_schedule(schedule=_EVERY_FIVE_MINUTES)])

        assert distributor.distribute_event.await_count == 3

    @pytest.mark.asyncio
    async def test_a_failed_occurrence_is_not_released(self, service: CronScheduler, distributor: MagicMock) -> None:
        """At-most-once is the right way round given the no-duplicate-runs guarantee, so a failed
        occurrence must not be handed back.

        There is no release path today, and this pins that there isn't one: the tempting fix for a
        transient publish failure is to release the claim so the next tick retries it, which would turn a
        dropped run into a duplicated one. The claim is a Redis key, so releasing it means deleting it.
        """
        distributor.distribute_event.side_effect = RuntimeError("NATS unavailable")

        await _run_tick(service, schedules=[_schedule(agent_id="broken")])

        removals = [call for call in service._store._redis.mock_calls if "delete" in call[0] or "unlink" in call[0]]
        assert removals == []


class TestScheduleSelection:
    @pytest.mark.asyncio
    async def test_an_invalid_stored_cron_is_reported_and_skipped(
        self, service: CronScheduler, distributor: MagicMock, caplog
    ) -> None:
        """Only a schedule migrated from a profile can hold one, and it never fired before either."""
        half_filled = {**{key: "" for key in _HOURLY}, "minute": "0"}

        with caplog.at_level(logging.ERROR):
            await _run_tick(service, schedules=[_schedule(schedule=half_filled)])

        distributor.distribute_event.assert_not_awaited()
        assert "Skipping schedule s-demo: its stored cron is not valid" in caplog.text

    @pytest.mark.asyncio
    async def test_a_schedule_whose_profile_is_gone_is_skipped(
        self, service: CronScheduler, distributor: MagicMock, caplog
    ) -> None:
        """Deleting a profile deletes its schedules; this covers a profile removed some other way."""
        with caplog.at_level(logging.WARNING):
            await _run_tick(service, missing_profiles=frozenset({("CronDemoAgent", "demo")}))

        distributor.distribute_event.assert_not_awaited()
        assert "its profile CronDemoAgent/demo no longer exists" in caplog.text

    @pytest.mark.asyncio
    async def test_a_schedule_of_a_class_that_is_not_schedulable_is_not_fired(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        await _run_tick(service, schedules=[_schedule(agent_class="ChatOnlyAgent")])

        distributor.distribute_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_fires_each_scheduled_instance(self, service: CronScheduler, distributor: MagicMock) -> None:
        await _run_tick(service, schedules=[_schedule(agent_id="a"), _schedule(agent_id="b")])

        fired = {call.kwargs["target_agent"].agent_id for call in distributor.distribute_event.call_args_list}
        assert fired == {"a", "b"}

    @pytest.mark.asyncio
    async def test_one_malformed_schedule_does_not_starve_the_others(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """A schedule migrated from a profile can hold a malformed cron. Letting it raise would abort the
        tick before the watermark advanced and every later tick would rediscover the same row — one bad
        schedule would permanently stop every other."""
        malformed = _schedule(
            agent_id="broken",
            schedule={
                "minute": "99",
                "hour": "*",
                "day_of_month": "*",
                "month": "*",
                "day_of_week": "*",
                "timezone": "UTC",
            },
        )
        await _run_tick(service, schedules=[malformed, _schedule(agent_id="healthy")])

        fired = {call.kwargs["target_agent"].agent_id for call in distributor.distribute_event.call_args_list}
        assert fired == {"healthy"}

    @pytest.mark.asyncio
    async def test_a_malformed_schedule_still_advances_the_watermark(self, service: CronScheduler) -> None:
        await _run_tick(service, schedules=[_schedule(agent_id="broken", schedule={"minute": "99"})])

        service._store.set_watermark.assert_awaited_once_with(_NOW)

    @pytest.mark.asyncio
    async def test_a_schedule_over_the_per_schedule_ceiling_is_skipped(self, distributor: MagicMock) -> None:
        """The save path rejects these, but only while the setting held its value. Lowering the ceiling
        must not leave the schedules that were admissible
        under the old one firing forever — the same write-validation-plus-scan-skip pairing a malformed
        schedule gets."""
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=100),
        )

        await _run_tick(service, schedules=[_schedule(schedule=_HOURLY)])

        distributor.distribute_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_over_ceiling_schedule_does_not_starve_the_others(self, distributor: MagicMock) -> None:
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=750),
        )
        every_five = _schedule(agent_id="greedy", schedule=_EVERY_FIVE_MINUTES)

        await _run_tick(service, schedules=[every_five, _schedule(agent_id="hourly", schedule=_HOURLY)])

        fired = {call.kwargs["target_agent"].agent_id for call in distributor.distribute_event.call_args_list}
        assert fired == {"hourly"}

    @pytest.mark.asyncio
    async def test_the_default_ceiling_skips_nothing(self, service: CronScheduler, distributor: MagicMock) -> None:
        """Every-minute is supported, so an untouched deployment must fire it."""
        await _run_tick(service, schedules=[_schedule(schedule={**_HOURLY, "minute": "*"})])

        distributor.distribute_event.assert_awaited()

    @pytest.mark.asyncio
    async def test_does_nothing_when_no_class_is_schedulable(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """With no schedulable class, no schedule fires, whatever is stored."""
        await _run_tick(service, schedulable=False)

        distributor.distribute_event.assert_not_awaited()


class TestDiagnostics:
    """These only log. The behaviour they describe is deliberate, so the tests assert that it is
    still in force — a warning that had quietly become a behaviour change would be worse than none."""

    @pytest.mark.asyncio
    async def test_warns_when_the_watermark_sits_in_the_future(
        self, service: CronScheduler, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A fast-clocked replica writes a watermark ahead of real time and every replica then fires
        nothing, with no error to show for it. The warning is the only signal that this is happening."""
        with caplog.at_level(logging.WARNING):
            await _run_tick(service, watermark=_NOW + timedelta(hours=1))

        assert "ahead of this replica's clock" in caplog.text

    @pytest.mark.asyncio
    async def test_a_future_watermark_is_still_allowed_to_be_overwritten(self, service: CronScheduler) -> None:
        """The watermark must stay free to move backwards — that is what lets a correctly-clocked
        replica repair a skewed one. Making it monotonic would freeze the skew in place permanently."""
        await _run_tick(service, watermark=_NOW + timedelta(hours=1))

        service._store.set_watermark.assert_awaited_once_with(_NOW)

    @pytest.mark.asyncio
    async def test_stays_quiet_on_a_normal_tick(self, service: CronScheduler, caplog: pytest.LogCaptureFixture) -> None:
        """A watermark inside the catch-up window and a clock that agrees with it — no diagnostics."""
        with caplog.at_level(logging.WARNING):
            await _run_tick(service, watermark=_NOW - timedelta(minutes=5))

        assert caplog.text == ""

    def test_warns_when_a_tick_outruns_its_lease(
        self, service: CronScheduler, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            service._warn_if_tick_outran_its_lease(service._lease_ttl + 1)

        assert "outrunning its" in caplog.text

    def test_silent_when_a_tick_finishes_inside_its_lease(
        self, service: CronScheduler, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            service._warn_if_tick_outran_its_lease(0.01)

        assert caplog.text == ""


class TestOccurrencesDroppedWhileOffline:
    """An occurrence falling due with no runner online is dropped, not queued — the watermark advances
    either way. That is deliberate, and it used to be indistinguishable from having nothing due."""

    @pytest.mark.asyncio
    async def test_warns_about_what_was_dropped(self, service: CronScheduler, caplog: pytest.LogCaptureFixture) -> None:
        offline_since = _LOCAL_NOW - timedelta(hours=2)
        with caplog.at_level(logging.WARNING):
            await _run_tick(
                service,
                agent_classes=[_agent_class(last_discovered=offline_since)],
            )

        assert "Skipped 1 occurrence(s) of schedule s-demo for CronDemoAgent/demo" in caplog.text
        assert str(offline_since) in caplog.text

    @pytest.mark.asyncio
    async def test_still_fires_nothing_for_an_offline_class(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """The warning reports the drop; it must not become a late run."""
        await _run_tick(service, agent_classes=[_offline_agent_class()])

        distributor.distribute_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_stays_quiet_when_an_offline_class_had_nothing_due(
        self, service: CronScheduler, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Offline is not itself the problem — only losing a run to it is."""
        with caplog.at_level(logging.WARNING):
            await _run_tick(
                service,
                agent_classes=[_offline_agent_class()],
                watermark=_NOW - timedelta(seconds=5),
            )

        assert caplog.text == ""

    @pytest.mark.asyncio
    async def test_does_not_report_occurrences_a_schedule_resumed_since_never_owed(
        self, service: CronScheduler, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The 12:00 occurrence predates the resume, so dropping it is not a loss worth a warning."""
        with caplog.at_level(logging.WARNING):
            await _run_tick(
                service,
                agent_classes=[_offline_agent_class()],
                schedules=[_schedule(effective_since=datetime(2026, 8, 11, 12, 0, 10, tzinfo=UTC))],
                watermark=_NOW - timedelta(minutes=5),
            )

        assert caplog.text == ""


class TestCatchUp:
    @pytest.mark.asyncio
    async def test_replays_occurrences_inside_the_catch_up_window(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        await _run_tick(service, watermark=_NOW - timedelta(minutes=10))

        distributor.distribute_event.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_drops_occurrences_older_than_the_catch_up_window(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """After long downtime a stale watermark would otherwise produce a burst of runs whose
        scheduled moment has long passed."""
        await _run_tick(service, watermark=_NOW - timedelta(days=3))

        assert distributor.distribute_event.await_count == 1

    def test_clamps_the_window_start_to_the_catch_up_horizon(self, service: CronScheduler) -> None:
        stale = _NOW - timedelta(days=3)

        assert service._clamp_window_start(stale, _NOW) == _NOW - timedelta(minutes=15)

    def test_keeps_a_recent_watermark(self, service: CronScheduler) -> None:
        recent = _NOW - timedelta(minutes=1)

        assert service._clamp_window_start(recent, _NOW) == recent

    def test_counts_the_occurrences_the_clamp_discarded(self, service: CronScheduler) -> None:
        """The lag alone does not say whether any business work was actually lost."""
        watermark = _NOW - timedelta(days=1)
        schedule = CronSchedule.model_validate(_HOURLY)

        dropped = service._count_clamped_away(
            [(schedule, _schedule())], watermark, service._clamp_window_start(watermark, _NOW)
        )

        assert dropped == 23

    def test_does_not_count_occurrences_before_a_schedule_existed(self, service: CronScheduler) -> None:
        """A schedule created inside the clamped-away span never owed what fell due before it."""
        watermark = _NOW - timedelta(days=1)
        schedule = CronSchedule.model_validate(_HOURLY)
        created = _schedule(effective_since=_NOW - timedelta(hours=3, minutes=30))

        dropped = service._count_clamped_away(
            [(schedule, created)], watermark, service._clamp_window_start(watermark, _NOW)
        )

        assert dropped == 3

    def test_counting_the_drop_happens_off_the_event_loop(self, service: CronScheduler) -> None:
        """The discarded span is the whole outage and the watermark key has no TTL, so this is the
        longest enumeration in a tick — it must not run where it can stall HTTP traffic."""
        import inspect

        assert not inspect.iscoroutinefunction(service._count_clamped_away)
        source = inspect.getsource(type(service)._load_schedulable_snapshot)
        assert "_count_clamped_away" in source

    def test_the_drop_count_is_capped_however_stale_the_watermark(self, service: CronScheduler) -> None:
        """Uncapped, a watermark years stale outruns the snapshot's timeout, so the tick aborts before
        advancing it — and every later tick faces a staler one. The stall is self-sustaining, and it
        would sit behind a number that only ever reaches a log line."""
        watermark = _NOW - timedelta(days=3650)
        every_minute = CronSchedule.model_validate({**_HOURLY, "minute": "*"})

        started = time.monotonic()
        dropped = service._count_clamped_away(
            [(every_minute, _schedule())], watermark, service._clamp_window_start(watermark, _NOW)
        )
        elapsed = time.monotonic() - started

        assert dropped == _MAX_CLAMPED_OCCURRENCES_COUNTED
        assert elapsed < 5

    def test_the_cap_bounds_the_total_rather_than_each_schedule(self, service: CronScheduler) -> None:
        """Per-schedule caps would make the work grow with the schedule count, which is the other way a
        tick outruns its budget."""
        watermark = _NOW - timedelta(days=3650)
        every_minute = CronSchedule.model_validate({**_HOURLY, "minute": "*"})
        schedules = [(every_minute, _schedule(agent_id=str(index))) for index in range(20)]

        dropped = service._count_clamped_away(schedules, watermark, service._clamp_window_start(watermark, _NOW))

        assert dropped == _MAX_CLAMPED_OCCURRENCES_COUNTED

    def test_reports_a_capped_count_as_a_lower_bound(self, service: CronScheduler, caplog) -> None:
        """`10000` read as exact would understate an outage by orders of magnitude."""
        watermark = _NOW - timedelta(days=3650)
        every_minute = CronSchedule.model_validate({**_HOURLY, "minute": "*"})

        with caplog.at_level(logging.WARNING):
            service._count_clamped_away(
                [(every_minute, _schedule())], watermark, service._clamp_window_start(watermark, _NOW)
            )

        assert "at least 10000 occurrence(s)" in caplog.text


class TestTheTickStaysOffTheEventLoop:
    """The scheduler runs inside the API process, so a synchronous Mongo read in the tick stalls every
    HTTP and WebSocket request for its duration — and the stall grows with the schedule count. Classes,
    schedules, profiles and threads are Beanie, awaited on the loop rather than offloaded to a thread."""

    @pytest.mark.asyncio
    async def test_the_snapshot_and_the_thread_are_awaited_not_offloaded(self, service: CronScheduler) -> None:
        with patch(f"{_MODULE}.asyncio.to_thread", wraps=asyncio.to_thread) as to_thread:
            scheduled_thread = await _run_tick(service)

        to_thread.assert_not_called()
        scheduled_thread.assert_awaited_once()


class TestRetention:
    """Every run of a schedule shares one thread, so nothing bounds that thread's history."""

    @pytest.mark.asyncio
    async def test_pruning_is_disabled_by_default(self, service: CronScheduler) -> None:
        """Merging this code must not start deleting anyone's history — an operator has to ask for it."""
        with patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than") as prune:
            await _run_tick(service)

        prune.assert_not_called()

    @pytest.mark.asyncio
    async def test_prunes_events_older_than_the_retention_window(self, distributor: MagicMock) -> None:
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(EVENT_RETENTION_DAYS=7),
        )
        with patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than", return_value=3) as prune:
            service._store.claim_retention_window = AsyncMock(return_value=True)
            await _run_tick(service, claim_retention=True)

        assert prune.call_args.args[0] == ["thread-1"]
        assert prune.call_args.args[1] == _NOW - timedelta(days=7)

    @pytest.mark.asyncio
    async def test_prunes_the_threads_of_paused_and_skipped_schedules_too(self, distributor: MagicMock) -> None:
        """Retention is a policy on old runs; a schedule that is paused or skipped still holds old runs."""
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(EVENT_RETENTION_DAYS=7),
        )
        with patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than", return_value=0) as prune:
            await _run_tick(service, claim_retention=True, all_thread_ids=["thread-1", "thread-of-paused"])

        assert prune.call_args.args[0] == ["thread-1", "thread-of-paused"]

    @pytest.mark.asyncio
    async def test_prunes_even_while_no_agent_class_is_schedulable(self, distributor: MagicMock) -> None:
        """With every schedulable agent gone nothing fires, but their schedules' old runs still age out."""
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(EVENT_RETENTION_DAYS=7),
        )
        with patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than", return_value=0) as prune:
            await _run_tick(service, schedulable=False, claim_retention=True, all_thread_ids=["thread-of-paused"])

        assert prune.call_args.args[0] == ["thread-of-paused"]

    @pytest.mark.asyncio
    async def test_another_replica_holding_the_window_skips_the_prune(self, distributor: MagicMock) -> None:
        """The claim is what keeps a bulk delete off the per-tick path."""
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(EVENT_RETENTION_DAYS=7),
        )
        with patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than") as prune:
            await _run_tick(service)

        prune.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_slow_prune_does_not_fail_the_tick(
        self, distributor: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Retention is housekeeping; the runs are what matter. The next interval retries.

        Patches the prune itself rather than `wait_for`: an earlier version stubbed `wait_for` with a
        two-item side_effect, but the first item was an empty snapshot, which short-circuits the
        `not scheduled_thread_ids` guard so the TimeoutError was never reached. That test passed with
        the whole `except TimeoutError` block deleted.
        """
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(EVENT_RETENTION_DAYS=7),
        )
        with (
            patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than", side_effect=TimeoutError),
            caplog.at_level(logging.WARNING),
        ):
            await _run_tick(service, claim_retention=True)

        service._store.set_watermark.assert_awaited_once_with(_NOW)
        assert "was abandoned" in caplog.text

    @pytest.mark.asyncio
    async def test_the_prune_budget_is_what_is_left_of_the_lease(self, distributor: MagicMock) -> None:
        """A flat `lease_ttl` here would let one tick run to 1.5x the lease, because the snapshot read may
        already have spent half of it — breaking the invariant the lease exists to hold."""
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(EVENT_RETENTION_DAYS=7, LEASE_TTL_SECONDS=120),
        )
        service._store.claim_retention_window = AsyncMock(return_value=True)

        with (
            patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than", return_value=0),
            patch(f"{_MODULE}.asyncio.wait_for", wraps=asyncio.wait_for) as wait_for,
        ):
            await service._prune_scheduled_history(
                _SchedulableSnapshot(scheduled_thread_ids=["thread-1"]),
                _NOW,
                _TickReport(),
                elapsed_seconds=100.0,
            )

        assert wait_for.call_args.kwargs["timeout"] == pytest.approx(20.0)

    @pytest.mark.asyncio
    async def test_an_exhausted_lease_still_leaves_a_usable_budget(self, distributor: MagicMock) -> None:
        """Passing zero or a negative timeout to `wait_for` fails instantly, which would turn a slow tick
        into a prune that can never run rather than one that gets a little less room."""
        service = CronScheduler(
            redis=MagicMock(),
            external_agent_event_distributor=distributor,
            settings=SchedulerSettings(EVENT_RETENTION_DAYS=7, LEASE_TTL_SECONDS=120),
        )
        service._store.claim_retention_window = AsyncMock(return_value=True)

        with (
            patch(f"{_MODULE}.PersistedAgentEventEntity.delete_events_older_than", return_value=0),
            patch(f"{_MODULE}.asyncio.wait_for", wraps=asyncio.wait_for) as wait_for,
        ):
            await service._prune_scheduled_history(
                _SchedulableSnapshot(scheduled_thread_ids=["thread-1"]),
                _NOW,
                _TickReport(),
                elapsed_seconds=500.0,
            )

        assert wait_for.call_args.kwargs["timeout"] > 0


class TestPublishFailureReporting:
    """Under a systemic outage every schedule fails at once with the same stack."""

    @pytest.mark.asyncio
    async def test_a_failure_does_not_stop_later_occurrences_of_the_same_schedule(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """The guard sits inside the per-occurrence loop, not around it. Schedule isolation comes from the
        caller's loop and would survive hoisting the guard, so only a multi-occurrence schedule pins it."""
        distributor.distribute_event.side_effect = [RuntimeError("NATS unavailable"), None, None]

        await _run_tick(service, schedules=[_schedule(schedule=_EVERY_FIVE_MINUTES)])

        assert distributor.distribute_event.await_count == 3

    @pytest.mark.asyncio
    async def test_every_lost_run_is_named(
        self, service: CronScheduler, distributor: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Collapsing these would hide which schedules lost work, which is the useful part."""
        distributor.distribute_event.side_effect = RuntimeError("NATS unavailable")

        with caplog.at_level(logging.ERROR):
            await _run_tick(service, schedules=[_schedule(agent_id="a"), _schedule(agent_id="b")])

        assert "CronDemoAgent/a" in caplog.text
        assert "CronDemoAgent/b" in caplog.text

    @pytest.mark.asyncio
    async def test_only_the_first_failure_of_a_tick_carries_a_traceback(
        self, service: CronScheduler, distributor: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A broker outage makes every stack identical, so repeating them buries the identities."""
        distributor.distribute_event.side_effect = RuntimeError("NATS unavailable")

        with caplog.at_level(logging.ERROR):
            await _run_tick(service, schedules=[_schedule(agent_id=agent_id) for agent_id in ("a", "b", "c")])

        assert len([record for record in caplog.records if record.exc_info]) == 1
        assert caplog.text.count("Failed to start scheduled run") == 3

    @pytest.mark.asyncio
    async def test_the_tick_summary_carries_the_total(
        self, service: CronScheduler, distributor: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        distributor.distribute_event.side_effect = RuntimeError("NATS unavailable")

        with caplog.at_level(logging.INFO):
            await _run_tick(service, schedules=[_schedule(agent_id="a"), _schedule(agent_id="b")])

        assert "publish_failures=2" in caplog.text


def _personal_schedule(schedule_id: str = "s-personal", owner_id: str = "owner-1"):
    """A personal schedule (#2656): owned, with a message, aimed at a chat agent."""
    return SimpleNamespace(
        **{
            **vars(_schedule(agent_class="ChatAgent", agent_id="helper", schedule_id=schedule_id)),
            "kind": ScheduleKind.PERSONAL,
            "tenant_id": "tenant-a",
            "owner": ScheduleActor(user_id=owner_id, display_name="Olga"),
            "message": "Summarise yesterday's tickets",
            "locale": "de",
            "token_scope": None,
        }
    )


def _chat_agent_class():
    return SimpleNamespace(
        agent_class="ChatAgent",
        last_discovered=_LOCAL_NOW,
        runs_schedules_of=lambda kind: kind == ScheduleKind.PERSONAL,
    )


class TestPersonalSchedules:
    @pytest.mark.asyncio
    async def test_sends_the_message_in_the_owners_name(self, service: CronScheduler, distributor: MagicMock) -> None:
        owner = fake_user()
        with patch(f"{_MODULE}.ScheduleOwnerResolver.resolve", new=AsyncMock(return_value=owner)):
            await _run_tick(service, schedules=[_personal_schedule()], agent_classes=[_chat_agent_class()])

        external_event = distributor.distribute_event.call_args[0][0]
        assert isinstance(external_event.event, UserMessageEvent)
        assert external_event.event.user == owner
        assert external_event.event.locale == "de"
        assert [m.content for m in external_event.event.messages] == ["Summarise yesterday's tickets"]
        assert distributor.distribute_event.call_args.kwargs["user"] == owner

    @pytest.mark.asyncio
    async def test_the_scope_the_schedule_was_saved_under_reaches_the_run(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """The agent's dispatcher reads the scope from the start event it receives, so it must survive the wire."""
        scope = ["aihub.user.service.schedule", "aihub.user.agent.ChatAgent.helper"]
        owner = fake_user().model_copy(update={"token_scope": scope})
        with patch(f"{_MODULE}.ScheduleOwnerResolver.resolve", new=AsyncMock(return_value=owner)):
            await _run_tick(service, schedules=[_personal_schedule()], agent_classes=[_chat_agent_class()])

        event = distributor.distribute_event.call_args[0][0].event
        assert UserMessageEvent.model_validate_json(event.model_dump_json()).user.token_scope == scope

    @pytest.mark.asyncio
    async def test_the_owner_is_a_member_of_the_runs_thread(self, service: CronScheduler) -> None:
        """The distributor refuses a user who is not in the thread, and the owner reads the runs there."""
        with patch(f"{_MODULE}.ScheduleOwnerResolver.resolve", new=AsyncMock(return_value=fake_user())):
            scheduled_thread = await _run_tick(
                service, schedules=[_personal_schedule()], agent_classes=[_chat_agent_class()]
            )

        members = scheduled_thread.call_args[0][3]
        assert [member.user_id for member in members] == [fake_user().id]

    @pytest.mark.asyncio
    async def test_a_blocked_owner_starts_nothing_and_says_why(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        record_run = AsyncMock()
        with patch(
            f"{_MODULE}.ScheduleOwnerResolver.resolve",
            new=AsyncMock(return_value=ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS),
        ):
            await _run_tick(
                service, schedules=[_personal_schedule()], agent_classes=[_chat_agent_class()], record_run=record_run
            )

        distributor.distribute_event.assert_not_awaited()
        record_run.assert_awaited_once_with(
            "s-personal",
            datetime(2026, 8, 11, 12, tzinfo=UTC),
            ScheduleRunOutcome.BLOCKED,
            ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS,
        )

    @pytest.mark.asyncio
    async def test_a_personal_schedule_on_an_agent_without_chat_is_skipped(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        """The class only handles the scheduled start event, so it could not take the message."""
        resolve = AsyncMock(return_value=fake_user())
        with patch(f"{_MODULE}.ScheduleOwnerResolver.resolve", new=resolve):
            await _run_tick(
                service,
                schedules=[_personal_schedule()],
                agent_classes=[SimpleNamespace(**{**vars(_agent_class("ChatAgent"))})],
            )

        distributor.distribute_event.assert_not_awaited()
        resolve.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_system_schedule_never_looks_up_an_owner(self, service: CronScheduler) -> None:
        resolve = AsyncMock()
        with patch(f"{_MODULE}.ScheduleOwnerResolver.resolve", new=resolve):
            await _run_tick(service)

        resolve.assert_not_awaited()


class TestOwnerLookupsPerTick:
    """The owner is looked up once per tick, so a morning of 08:00 schedules costs one lookup per user."""

    @staticmethod
    def _rebuild_owner(failing_owner: str | None = None) -> AsyncMock:
        async def rebuild(user_id: str, tenant_id: str):
            if user_id == failing_owner:
                raise ConnectionError("Keycloak unreachable")
            return fake_user().model_copy(update={"id": user_id})

        return AsyncMock(side_effect=rebuild)

    @pytest.mark.asyncio
    async def test_ten_schedules_of_one_owner_due_together_look_the_owner_up_once(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        rebuild_owner = self._rebuild_owner()
        with (
            patch(f"{_MODULE}.ScheduleOwnerResolver.rebuild_owner", new=rebuild_owner),
            patch(f"{_MODULE}.ScheduleOwnerResolver.block_reason", return_value=None),
        ):
            await _run_tick(
                service,
                schedules=[_personal_schedule(schedule_id=f"s-{i}") for i in range(10)],
                agent_classes=[_chat_agent_class()],
            )

        rebuild_owner.assert_awaited_once_with("owner-1", "tenant-a")
        assert distributor.distribute_event.await_count == 10

    @pytest.mark.asyncio
    async def test_every_tick_looks_the_owner_up_afresh(self, service: CronScheduler) -> None:
        """Nothing is kept between ticks, so access the owner lost stops their next occurrence."""
        rebuild_owner = self._rebuild_owner()
        with (
            patch(f"{_MODULE}.ScheduleOwnerResolver.rebuild_owner", new=rebuild_owner),
            patch(f"{_MODULE}.ScheduleOwnerResolver.block_reason", return_value=None),
        ):
            for _ in range(2):
                await _run_tick(service, schedules=[_personal_schedule()], agent_classes=[_chat_agent_class()])

        assert rebuild_owner.await_count == 2

    @pytest.mark.asyncio
    async def test_a_keycloak_failure_fails_only_that_owners_runs(
        self, service: CronScheduler, distributor: MagicMock
    ) -> None:
        record_run = AsyncMock()
        rebuild_owner = self._rebuild_owner(failing_owner="owner-down")
        with (
            patch(f"{_MODULE}.ScheduleOwnerResolver.rebuild_owner", new=rebuild_owner),
            patch(f"{_MODULE}.ScheduleOwnerResolver.block_reason", return_value=None),
        ):
            await _run_tick(
                service,
                schedules=[
                    _personal_schedule(schedule_id="s-down-1", owner_id="owner-down"),
                    _personal_schedule(schedule_id="s-up", owner_id="owner-up"),
                    _personal_schedule(schedule_id="s-down-2", owner_id="owner-down"),
                ],
                agent_classes=[_chat_agent_class()],
                record_run=record_run,
            )

        outcomes = {call.args[0]: call.args[2] for call in record_run.await_args_list}
        assert outcomes == {
            "s-down-1": ScheduleRunOutcome.FAILED_TO_START,
            "s-up": ScheduleRunOutcome.STARTED,
            "s-down-2": ScheduleRunOutcome.FAILED_TO_START,
        }
        # The failure is shared by the owner's schedules in the tick rather than retried, timeout and all, for each.
        assert [call.args[0] for call in rebuild_owner.await_args_list] == ["owner-down", "owner-up"]
        assert distributor.distribute_event.await_count == 1
