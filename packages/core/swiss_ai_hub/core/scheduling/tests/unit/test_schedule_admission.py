"""Admission control for schedules: rejecting the cost at save time rather than metering it later.

A cron expression is a declaration, so how much work it produces is knowable before the first run. These
tests pin the two ceilings and, just as importantly, pin that neither of them rejects anything by default.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from swiss_ai_hub.core.persistence.scheduling.schedule_block_reason import ScheduleBlockReason
from swiss_ai_hub.core.persistence.scheduling.schedule_run_outcome import ScheduleRunOutcome
from swiss_ai_hub.core.scheduling.cron_schedule import CronSchedule
from swiss_ai_hub.core.scheduling.schedule_admission import ScheduleAdmission
from swiss_ai_hub.core.scheduling.scheduler_settings import SchedulerSettings

_MODULE = "swiss_ai_hub.core.scheduling.schedule_admission"
_EVERY_MINUTE = {"minute": "*", "hour": "*", "day_of_month": "*", "month": "*", "day_of_week": "*", "timezone": "UTC"}
_HOURLY = {**_EVERY_MINUTE, "minute": "0"}
_DAILY = {**_HOURLY, "hour": "3"}


def _schedule(raw: dict) -> CronSchedule:
    return CronSchedule.model_validate(raw)


def _stored(
    schedule_id: str,
    raw: dict | None = None,
    *,
    active: bool = True,
    last_run_outcome: ScheduleRunOutcome | None = None,
    blocked_reason: ScheduleBlockReason | None = None,
):
    """A stored schedule, as `ScheduleEntity.find_active` or `find_for_owner` returns it."""
    cron = raw or _HOURLY

    def parsed_cron() -> CronSchedule | None:
        try:
            return CronSchedule.model_validate(cron)
        except ValidationError:
            return None

    return SimpleNamespace(
        id=schedule_id,
        cron=cron,
        parsed_cron=parsed_cron,
        active=active,
        last_run_outcome=last_run_outcome,
        blocked_reason=blocked_reason,
    )


def _blocked(schedule_id: str, raw: dict | None = None):
    """A schedule whose last occurrence was not started because its owner may not run it, as the scheduler records."""
    return _stored(
        schedule_id,
        raw,
        last_run_outcome=ScheduleRunOutcome.BLOCKED,
        blocked_reason=ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS,
    )


def _reject(schedule: CronSchedule, settings: SchedulerSettings, stored: list | None = None) -> str | None:
    """Checks the schedule as an edit of the stored schedule `demo`."""
    with patch(f"{_MODULE}.ScheduleEntity.find_active", return_value=stored or []):
        return asyncio.run(ScheduleAdmission.rejection_reason(schedule, "demo", settings))


class TestTheDefaultsRejectNothing:
    """The review this replaced landed on a platform-wide constant that was simultaneously too low to
    allow a supported schedule and too high to signal a broken scheduler. A default that rejects nothing
    cannot repeat that: an operator picks the number for their own deployment, or there is no number."""

    def test_every_minute_is_admissible_out_of_the_box(self) -> None:
        """The tightest schedule cron can express is supported, so the default must not refuse it."""
        assert _reject(_schedule(_EVERY_MINUTE), SchedulerSettings()) is None

    def test_the_aggregate_check_is_off_by_default(self) -> None:
        already_running = [_stored(str(index), _EVERY_MINUTE) for index in range(50)]

        assert _reject(_schedule(_EVERY_MINUTE), SchedulerSettings(), already_running) is None


class TestThePerScheduleCeiling:
    def test_rejects_a_schedule_over_the_configured_ceiling(self) -> None:
        """Hourly is 720 runs in 30 days, so a ceiling of 500 refuses it."""
        settings = SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=500)

        rejection = _reject(_schedule(_HOURLY), settings)

        assert rejection is not None
        assert "500" in rejection

    def test_admits_a_schedule_exactly_at_the_ceiling(self) -> None:
        """Hourly is 720 runs in 30 days, so a ceiling of 720 is a bound rather than an off-by-one."""
        assert _reject(_schedule(_HOURLY), SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=720)) is None

    def test_names_the_problem_rather_than_the_mechanism(self) -> None:
        """The message reaches an admin looking at a form, which is the whole point of checking here."""
        rejection = _reject(_schedule(_EVERY_MINUTE), SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=100))

        assert "runs more than 100 times per 30 days" in rejection


class TestTheAggregateCeiling:
    """400 hourly schedules are 288,000 runs a month and every one of them is unremarkable on its own. The
    total is the only place that configuration is visible."""

    def test_rejects_a_schedule_that_pushes_the_total_over(self) -> None:
        """Two hourly schedules already stored is 1440; a third takes the estate to 2160 over a 2000 cap,
        and neither of the three looks remarkable on its own."""
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=2000)
        already_running = [_stored("a"), _stored("b")]

        rejection = _reject(_schedule(_HOURLY), settings, already_running)

        assert rejection is not None
        assert "limit of 2000 runs per 30 days" in rejection

    def test_reveals_no_count_of_other_schedules(self) -> None:
        """The total spans every tenant; the message must not tell one tenant's admin what the others schedule."""
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=2000)

        rejection = _reject(_schedule(_HOURLY), settings, [_stored("a"), _stored("b")])

        assert "1440" not in rejection
        assert "2160" not in rejection

    def test_admits_when_the_total_still_fits(self) -> None:
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=1000)

        assert _reject(_schedule(_DAILY), settings, [_stored("a", _DAILY)]) is None

    def test_a_schedule_is_not_counted_against_itself(self) -> None:
        """Otherwise the first edit of a schedule sitting near the ceiling could never be saved again,
        because its own current cron would be counted alongside its replacement."""
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=800)
        stored_self = _stored("demo", _HOURLY)

        assert _reject(_schedule(_HOURLY), settings, [stored_self]) is None

    def test_a_new_schedule_counts_every_stored_one(self) -> None:
        """Without an id there is nothing to exclude, so a stored schedule named `demo` counts too."""
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=800)

        with patch(f"{_MODULE}.ScheduleEntity.find_active", return_value=[_stored("demo", _HOURLY)]):
            rejection = asyncio.run(ScheduleAdmission.rejection_reason(_schedule(_HOURLY), None, settings))

        assert rejection is not None

    def test_a_stored_row_that_cannot_be_parsed_does_not_block_every_save(self) -> None:
        """Only a schedule migrated from a profile can be invalid, and it never fires. It is a reason to
        undercount, never a reason to refuse writes until somebody finds it."""
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=800)
        broken = _stored("a", {**_HOURLY, "minute": "99"})

        assert _reject(_schedule(_HOURLY), settings, [broken]) is None


class TestTheCountingIsBounded:
    """Same discipline as the clamp's drop count: once the verdict cannot change, counting on only makes
    the rejection slower to reach — and this one runs while an admin waits on an HTTP response."""

    def test_counting_stops_once_the_ceiling_is_passed(self) -> None:
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=10)
        estate = [_stored(str(index), _EVERY_MINUTE) for index in range(500)]

        with patch(f"{_MODULE}.ScheduleEntity.find_active", return_value=estate):
            with patch(f"{_MODULE}.CronScheduleCalculator.runs_per_month", side_effect=[11, 11]) as runs_per_month:
                asyncio.run(ScheduleAdmission.rejection_reason(_schedule(_HOURLY), "demo", settings))

        # Once for the schedule being saved, once for the first stored schedule — which already passed it.
        assert runs_per_month.call_count == 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(_EVERY_MINUTE, 43_200), (_HOURLY, 720), ({**_HOURLY, "minute": "*/5"}, 8_640), (_DAILY, 30)],
)
def test_runs_per_month_matches_the_schedule(raw: dict, expected: int) -> None:
    """Pinned because the two ceilings are meaningless if the number they compare against drifts."""
    from swiss_ai_hub.core.scheduling.cron_schedule_calculator import CronScheduleCalculator

    assert CronScheduleCalculator.runs_per_month(_schedule(raw), 100_000) == expected


class TestAnUnreachableCeilingCostsNothing:
    """Confirming an every-minute schedule sits within the default 43,200 means 43,200 croniter steps —
    half a second, spent to reach an answer that was never in doubt. On the scan side that is paid per
    such schedule on every tick; on the save side it is paid inside the request an admin is waiting on."""

    def test_nothing_is_counted_when_no_ceiling_can_reject(self) -> None:
        with patch(f"{_MODULE}.CronScheduleCalculator.runs_per_month") as counted:
            assert _reject(_schedule(_EVERY_MINUTE), SchedulerSettings()) is None

        counted.assert_not_called()

    def test_counting_resumes_once_a_ceiling_is_enforced(self) -> None:
        settings = SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=500)

        with patch(f"{_MODULE}.CronScheduleCalculator.runs_per_month", return_value=501) as counted:
            assert _reject(_schedule(_HOURLY), settings) is not None

        counted.assert_called_once()

    def test_the_aggregate_ceiling_alone_is_enough_to_count(self) -> None:
        """The per-schedule default is unreachable, but the total is not — so the schedule still has to be
        measured to know what it contributes."""
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=100)

        assert _reject(_schedule(_HOURLY), settings) is not None


class TestTheCountingStaysOffTheEventLoop:
    """The API serves every request on one event loop, and the Schedules editor asks for a verdict on every edit.
    With a total ceiling of 100k the counting takes a second or two, so it must not run on that loop."""

    def test_the_counting_runs_in_a_worker_thread(self) -> None:
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=1000)

        with (
            patch(f"{_MODULE}.ScheduleEntity.find_active", return_value=[_stored("a")]),
            patch(f"{_MODULE}.asyncio.to_thread", wraps=asyncio.to_thread) as to_thread,
        ):
            asyncio.run(ScheduleAdmission.rejection_reason(_schedule(_HOURLY), None, settings))

        to_thread.assert_awaited_once()
        assert to_thread.await_args.args[0] == ScheduleAdmission._verdict

    def test_no_ceiling_means_no_thread_either(self) -> None:
        """With nothing to count, nothing is handed to a thread."""
        with patch(f"{_MODULE}.asyncio.to_thread") as to_thread:
            assert (
                asyncio.run(ScheduleAdmission.rejection_reason(_schedule(_HOURLY), None, SchedulerSettings())) is None
            )

        to_thread.assert_not_called()

    def test_the_stored_schedules_are_read_only_for_a_total_ceiling(self) -> None:
        """The per-schedule ceiling needs no other schedule, so it costs no database read."""
        settings = SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=500)

        with patch(f"{_MODULE}.ScheduleEntity.find_active") as find_active:
            assert asyncio.run(ScheduleAdmission.rejection_reason(_schedule(_HOURLY), None, settings)) is not None

        find_active.assert_not_called()


class TestBlockedSchedulesCostNothing:
    """A blocked schedule's owner may not run it, so it fires nothing; counting it would let a deleted owner's
    schedules hold a share of the ceiling forever."""

    def test_a_blocked_schedule_is_left_out_of_the_total(self) -> None:
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=1000)
        assert _reject(_schedule(_HOURLY), settings, [_blocked("blocked", _HOURLY)]) is None

    def test_a_schedule_whose_block_was_lifted_counts_again(self) -> None:
        """An owner's save or resume clears the reason once they may run it again; the occurrence it describes was
        still not started, so the outcome stays, and the schedule must count from then on."""
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=1000)
        lifted = _stored("lifted", _HOURLY, last_run_outcome=ScheduleRunOutcome.BLOCKED)

        assert _reject(_schedule(_HOURLY), settings, [lifted]) is not None

    @pytest.mark.parametrize("outcome", [None, ScheduleRunOutcome.STARTED, ScheduleRunOutcome.FAILED_TO_START])
    def test_any_other_schedule_still_counts(self, outcome: ScheduleRunOutcome | None) -> None:
        settings = SchedulerSettings(MAX_TOTAL_RUNS_PER_MONTH=1000)
        running = _stored("running", _HOURLY, last_run_outcome=outcome)

        assert _reject(_schedule(_HOURLY), settings, [running]) is not None


_OWNER_ID = "owner-1"
_TENANT_ID = "tenant-a"


def _reject_personal(
    schedule: CronSchedule,
    settings: SchedulerSettings,
    owned: list | None = None,
    schedule_id: str | None = None,
) -> str | None:
    """Checks the schedule as one of `owner-1`'s personal schedules in `tenant-a`, with `owned` their stored ones."""
    with (
        patch(f"{_MODULE}.ScheduleEntity.find_active", return_value=[]),
        patch(f"{_MODULE}.ScheduleEntity.find_for_owner", return_value=owned or []) as find_for_owner,
    ):
        rejection = asyncio.run(
            ScheduleAdmission.rejection_reason(
                schedule, schedule_id, settings, owner_id=_OWNER_ID, tenant_id=_TENANT_ID
            )
        )
    if find_for_owner.called:
        find_for_owner.assert_called_once_with(_TENANT_ID, _OWNER_ID)
    return rejection


class TestThePerOwnerCeiling:
    """One user's personal schedules together, so no one user drains the deployment or polls a chat agent."""

    def test_is_on_by_default(self) -> None:
        assert SchedulerSettings().enforced_owner_ceiling == 1500

    def test_refuses_an_every_minute_personal_schedule_by_default(self) -> None:
        assert _reject_personal(_schedule(_EVERY_MINUTE), SchedulerSettings()) is not None

    def test_admits_a_daily_personal_schedule_by_default(self) -> None:
        assert _reject_personal(_schedule(_DAILY), SchedulerSettings()) is None

    def test_counts_the_owners_other_schedules_with_the_new_one(self) -> None:
        """Hourly is 720 runs in 30 days: two fit under 1500, a third does not."""
        owned = [_stored("a", _HOURLY), _stored("b", _HOURLY)]

        assert _reject_personal(_schedule(_HOURLY), SchedulerSettings(), owned[:1]) is None
        assert _reject_personal(_schedule(_HOURLY), SchedulerSettings(), owned) is not None

    def test_tells_the_owner_their_own_numbers(self) -> None:
        rejection = _reject_personal(_schedule(_HOURLY), SchedulerSettings(), [_stored("a"), _stored("b")])

        assert "your personal schedules would run more than 1500 times per 30 days" in rejection
        assert "already run 1440 times" in rejection

    def test_an_edit_is_not_counted_against_its_own_old_version(self) -> None:
        owned = [_stored("a", _HOURLY), _stored("edited", _HOURLY)]

        assert _reject_personal(_schedule(_HOURLY), SchedulerSettings(), owned, schedule_id="edited") is None

    def test_paused_schedules_do_not_count(self) -> None:
        owned = [_stored("a", _HOURLY, active=False), _stored("b", _HOURLY, active=False)]

        assert _reject_personal(_schedule(_HOURLY), SchedulerSettings(), owned) is None

    def test_blocked_schedules_do_not_count(self) -> None:
        owned = [_blocked(str(i), _HOURLY) for i in range(2)]

        assert _reject_personal(_schedule(_HOURLY), SchedulerSettings(), owned) is None

    def test_zero_disables_it(self) -> None:
        settings = SchedulerSettings(MAX_RUNS_PER_OWNER_PER_MONTH=0)

        assert _reject_personal(_schedule(_EVERY_MINUTE), settings) is None

    def test_a_system_schedule_is_not_held_to_it(self) -> None:
        """System schedules belong to the tenant, so no owner's allowance applies."""
        with patch(f"{_MODULE}.ScheduleEntity.find_for_owner") as find_for_owner:
            assert _reject(_schedule(_EVERY_MINUTE), SchedulerSettings()) is None

        find_for_owner.assert_not_called()

    def test_the_per_schedule_ceiling_is_named_first(self) -> None:
        """A single schedule over its own limit is the problem to fix, whatever the owner's others run."""
        settings = SchedulerSettings(MAX_RUNS_PER_SCHEDULE_PER_MONTH=500)

        assert "for a single schedule" in _reject_personal(_schedule(_HOURLY), settings)

    def test_an_owner_without_a_tenant_is_a_programming_error(self) -> None:
        with pytest.raises(ValueError, match="both or neither"):
            asyncio.run(ScheduleAdmission.rejection_reason(_schedule(_HOURLY), owner_id=_OWNER_ID))
