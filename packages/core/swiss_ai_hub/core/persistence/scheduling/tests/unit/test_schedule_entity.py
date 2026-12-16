import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from beanie import PydanticObjectId
from pymongo.errors import DuplicateKeyError

from swiss_ai_hub.core.persistence.scheduling.schedule_actor import ScheduleActor
from swiss_ai_hub.core.persistence.scheduling.schedule_block_reason import ScheduleBlockReason
from swiss_ai_hub.core.persistence.scheduling.schedule_entity import ScheduleEntity
from swiss_ai_hub.core.persistence.scheduling.schedule_kind import ScheduleKind
from swiss_ai_hub.core.persistence.scheduling.schedule_run_outcome import ScheduleRunOutcome

pytestmark = pytest.mark.beanie

_HOURLY = {"minute": "0", "hour": "*", "day_of_month": "*", "month": "*", "day_of_week": "*", "timezone": "UTC"}
_SINCE = datetime(2026, 12, 1, 8, tzinfo=UTC)


def _schedule(
    *,
    schedule_id: PydanticObjectId | None = None,
    tenant_id: str = "tenant-a",
    agent_id: str = "demo",
    cron: dict | None = None,
    effective_since: datetime = _SINCE,
) -> ScheduleEntity:
    return ScheduleEntity(
        id=schedule_id or PydanticObjectId(),
        name="Daily triage",
        agent_class="CronDemoAgent",
        agent_id=agent_id,
        cron=cron or _HOURLY,
        tenant_id=tenant_id,
        effective_since=effective_since,
        thread_id=PydanticObjectId(),
    )


class TestStoredCron:
    async def test_a_valid_cron_is_parsed(self):
        stored = await _schedule().insert()

        loaded = await ScheduleEntity.get(stored.id)

        assert loaded.parsed_cron().expression == "0 * * * *"

    async def test_an_invalid_cron_still_loads_and_parses_to_none(self):
        """Only a migrated row can hold one, and the page must still be able to show it as invalid."""
        stored = await _schedule(cron={**_HOURLY, "minute": "99"}).insert()

        loaded = await ScheduleEntity.get(stored.id)

        assert loaded.cron["minute"] == "99"
        assert loaded.parsed_cron() is None


class TestDatesComeBackAware:
    async def test_effective_since_is_utc_aware_after_a_round_trip(self):
        """The scheduler compares it with aware datetimes; a naive one would raise mid-tick."""
        stored = await _schedule().insert()

        loaded = await ScheduleEntity.get(stored.id)

        assert loaded.effective_since == _SINCE
        assert loaded.effective_since.tzinfo is not None


class TestInsertIfAbsent:
    async def test_inserts_a_new_schedule(self):
        schedule = _schedule()

        assert await ScheduleEntity.insert_if_absent(schedule) is True
        assert (await ScheduleEntity.get(schedule.id)).name == "Daily triage"

    async def test_leaves_an_existing_schedule_untouched(self):
        """A second replica's write must not move the first one's floor or overwrite what an admin changed."""
        schedule_id = PydanticObjectId()
        await ScheduleEntity.insert_if_absent(_schedule(schedule_id=schedule_id))
        later = _schedule(schedule_id=schedule_id, effective_since=_SINCE + timedelta(hours=1))

        assert await ScheduleEntity.insert_if_absent(later) is False
        assert (await ScheduleEntity.get(schedule_id)).effective_since == _SINCE

    async def test_concurrent_inserts_leave_one_schedule(self):
        """Every replica starts the migration at once; the deterministic id and `$setOnInsert` converge them.

        A racing upsert may still lose with a duplicate key on the `_id` index, which is the same outcome: the
        schedule exists once, with the winner's fields. How many racers report having inserted is not asserted:
        FerretDB reports it for every racer whose upsert overlapped (199 of 200 rounds of five, measured 2026-12-16).
        """
        schedule_id = PydanticObjectId()
        writes = [
            _schedule(schedule_id=schedule_id, effective_since=_SINCE + timedelta(minutes=index)) for index in range(5)
        ]

        results = await asyncio.gather(*(ScheduleEntity.insert_if_absent(w) for w in writes), return_exceptions=True)

        assert [r for r in results if not isinstance(r, bool | DuplicateKeyError)] == []
        assert any(r is True for r in results)
        assert await ScheduleEntity.find({"_id": schedule_id}).count() == 1
        assert (await ScheduleEntity.get(schedule_id)).effective_since in {w.effective_since for w in writes}


class TestQueries:
    async def test_find_in_tenant_does_not_reach_another_tenant(self):
        stored = await _schedule(tenant_id="tenant-a").insert()

        assert await ScheduleEntity.find_in_tenant("tenant-a", stored.id) is not None
        assert await ScheduleEntity.find_in_tenant("tenant-b", stored.id) is None

    async def test_find_active_leaves_out_paused_schedules(self):
        active = await _schedule().insert()
        paused = _schedule()
        paused.active = False
        await paused.insert()

        assert [s.id for s in await ScheduleEntity.find_active()] == [active.id]

    async def test_delete_for_profile_reaches_every_tenant(self):
        """Profiles belong to no tenant, so deleting one deletes its schedules wherever they were made."""
        await _schedule(tenant_id="tenant-a").insert()
        await _schedule(tenant_id="tenant-b").insert()
        other = await _schedule(agent_id="other").insert()

        assert await ScheduleEntity.delete_for_profile("CronDemoAgent", "demo") == 2
        assert [s.id for s in await ScheduleEntity.find_all().to_list()] == [other.id]

    async def test_delete_for_tenant_leaves_other_tenants_alone(self):
        await _schedule(tenant_id="gone").insert()
        kept = await _schedule(tenant_id="kept").insert()

        assert await ScheduleEntity.delete_for_tenant("gone") == 1
        assert [s.id for s in await ScheduleEntity.find_all().to_list()] == [kept.id]


class TestAllThreadIds:
    async def test_lists_every_schedules_thread_paused_ones_included(self):
        """What retention prunes: a paused schedule's old runs fall under the retention window too."""
        active = await _schedule().insert()
        paused = _schedule()
        paused.active = False
        await paused.insert()

        assert sorted(await ScheduleEntity.all_thread_ids()) == sorted([str(active.thread_id), str(paused.thread_id)])


class TestRecordRun:
    async def test_writes_the_last_run_and_its_outcome(self):
        stored = await _schedule().insert()
        occurrence = datetime(2026, 12, 11, 9, tzinfo=UTC)

        await ScheduleEntity.record_run(stored.id, occurrence, ScheduleRunOutcome.FAILED_TO_START)

        loaded = await ScheduleEntity.get(stored.id)
        assert loaded.last_run_at == occurrence
        assert loaded.last_run_outcome == ScheduleRunOutcome.FAILED_TO_START

    async def test_does_not_overwrite_an_edit_made_meanwhile(self):
        """One `$set` of its own two fields, so the scheduler cannot undo a rename it never read."""
        stored = await _schedule().insert()
        edited = await ScheduleEntity.get(stored.id)
        edited.name = "Renamed"
        await edited.save_changes()

        await ScheduleEntity.record_run(stored.id, _SINCE, ScheduleRunOutcome.STARTED)

        assert (await ScheduleEntity.get(stored.id)).name == "Renamed"

    async def test_a_blocked_run_keeps_its_reason(self):
        stored = await _schedule().insert()

        await ScheduleEntity.record_run(
            stored.id, _SINCE, ScheduleRunOutcome.BLOCKED, ScheduleBlockReason.OWNER_LEFT_TENANT
        )

        loaded = await ScheduleEntity.get(stored.id)
        assert loaded.last_run_outcome == ScheduleRunOutcome.BLOCKED
        assert loaded.blocked_reason == ScheduleBlockReason.OWNER_LEFT_TENANT

    async def test_a_started_run_clears_the_reason(self):
        """Once the owner may run it again, the page must stop saying why it did not."""
        stored = await _schedule().insert()
        await ScheduleEntity.record_run(
            stored.id, _SINCE, ScheduleRunOutcome.BLOCKED, ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS
        )

        await ScheduleEntity.record_run(stored.id, _SINCE + timedelta(hours=1), ScheduleRunOutcome.STARTED)

        loaded = await ScheduleEntity.get(stored.id)
        assert loaded.last_run_outcome == ScheduleRunOutcome.STARTED
        assert loaded.blocked_reason is None


class TestFindForOwner:
    async def test_lists_only_the_owners_schedules_in_the_tenant(self):
        own = _schedule()
        own.kind = ScheduleKind.PERSONAL
        own.owner = ScheduleActor(user_id="owner-1", display_name="Olga")
        await own.insert()
        elsewhere = _schedule(tenant_id="tenant-b")
        elsewhere.owner = ScheduleActor(user_id="owner-1", display_name="Olga")
        await elsewhere.insert()
        someone_else = _schedule()
        someone_else.owner = ScheduleActor(user_id="owner-2", display_name="Paul")
        await someone_else.insert()
        await _schedule().insert()

        assert [s.id for s in await ScheduleEntity.find_for_owner("tenant-a", "owner-1")] == [own.id]


class TestThreadIdIsUnique:
    async def test_two_schedules_cannot_share_a_thread(self):
        """Retention prunes exactly the stored thread ids, so a shared one would mix two histories."""
        first = await _schedule().insert()
        second = _schedule()
        second.thread_id = first.thread_id

        with pytest.raises(DuplicateKeyError):
            await second.insert()
