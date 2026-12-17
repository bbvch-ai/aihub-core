"""The startup migration that turns a profile's `cron` field into a system schedule of its own (#2655, AC3).

Every API replica runs it on every start, before the scheduler, so it has to converge when replicas race, keep the
runs fired before the upgrade in one thread, keep catch-up across the restart, and keep an invalid schedule visible.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest
from cryptography.fernet import Fernet
from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.persistence import (
    AgentConfigEntityDocument,
    AgentInstanceRef,
    ScheduleEntity,
    ScheduleKind,
    ThreadEntity,
)
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.scheduling import SchedulerSettings

from swiss_ai_hub.api.runners.lifetime.profile_cron_schedule_migration import ProfileCronScheduleMigration

pytestmark = pytest.mark.beanie

_HOURLY = {"minute": "0", "hour": "*", "day_of_month": "*", "month": "*", "day_of_week": "*", "timezone": "UTC"}
_TENANT = "startup-tenant"


@pytest.fixture(autouse=True)
def _instance_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIHUB_CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode())


@pytest.fixture(autouse=True)
def roles() -> list[Mock]:
    """The stored roles the migration reads tenants from; none unless a test adds some."""
    stored: list[Mock] = []

    def matching(*, access_rules__in: list[str]) -> list[Mock]:
        return [role for role in stored if set(role.access_rules) & set(access_rules__in)]

    with patch.object(RoleEntity, "objects", side_effect=matching):
        yield stored


@pytest.fixture(autouse=True)
def ceilings() -> dict[str, list[str]]:
    """Each stored tenant's ceiling; the two tenants the tests use may administer everything unless a test says not."""
    stored: dict[str, list[str]] = {"acme": ["aihub.admin.>"], "globex": ["aihub.admin.>"]}

    def matching(*, id__in: list[str]) -> list[Mock]:
        return [Mock(id=tenant_id, access_rules=rules) for tenant_id, rules in stored.items() if tenant_id in id__in]

    with patch.object(TenantMetadataEntity, "objects", side_effect=matching):
        yield stored


def _role(tenant_id: str | None, *rules: str, name: str = "InboxAdmin") -> Mock:
    role = Mock()
    role.name = name
    role.tenant_id = tenant_id
    role.access_rules = list(rules)
    return role


_INBOX_ADMIN = "aihub.admin.agent.CronDemoAgent.inbox"


async def _profile(
    agent_id: str = "inbox",
    cron: object = _HOURLY,
    default_for_tenant_id: str | None = None,
    **config_data: object,
) -> AgentConfigEntityDocument:
    data = {"system_prompt": "hi", **config_data}
    if cron is not None:
        data["cron"] = cron
    return await AgentConfigEntityDocument(
        agent_class="CronDemoAgent",
        agent_id=agent_id,
        name=LocaleString(en="Inbox triage", de="Posteingang"),
        description=LocaleString(en="Files mail"),
        icon="mage:robot",
        config_data=data,
        default_for_tenant_id=default_for_tenant_id,
    ).insert()


async def _run() -> list[str]:
    return await ProfileCronScheduleMigration(_TENANT).run()


async def _stored_profile(agent_id: str = "inbox") -> AgentConfigEntityDocument:
    return await AgentConfigEntityDocument.find_for_class_and_id("CronDemoAgent", agent_id)


class TestASchedulesProfile:
    async def test_becomes_one_active_system_schedule_in_the_startup_tenant(self):
        await _profile()

        assert await _run() == ["CronDemoAgent/inbox"]

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.kind == ScheduleKind.SYSTEM
        assert schedule.active is True
        assert schedule.tenant_id == _TENANT
        assert schedule.created_by is None
        assert (schedule.agent_class, schedule.agent_id) == ("CronDemoAgent", "inbox")
        assert schedule.name == "Posteingang"  # the platform default locale
        assert schedule.cron == _HOURLY

    async def test_loses_its_cron_key_and_keeps_everything_else(self):
        await _profile()

        await _run()

        assert (await _stored_profile()).config_data == {"system_prompt": "hi"}

    async def test_keeps_the_thread_its_earlier_runs_fired_into(self):
        """The profile's keyed thread id, so the history from before the upgrade stays one thread."""
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        agent = AgentInstanceRef(agent_class="CronDemoAgent", agent_id="inbox")
        assert schedule.thread_id == ThreadEntity.scheduled_thread_id(agent)

    async def test_gets_a_floor_one_catch_up_window_back_so_runs_due_during_the_restart_still_fire(self):
        before = datetime.now(UTC)
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        catch_up = SchedulerSettings().max_catchup
        assert before - catch_up - timedelta(seconds=1) <= schedule.effective_since <= datetime.now(UTC) - catch_up


class TestTheSchedulesTenant:
    """A profile has no tenant field, but records the tenant it was made in; its schedule goes there."""

    async def test_is_the_tenant_whose_role_holds_the_profiles_admin_rule(self, roles: list[Mock]):
        """Creating a profile gives the creator's tenant a role with its admin rule, so that tenant's admins keep it."""
        roles.append(_role("acme", _INBOX_ADMIN))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == "acme"

    async def test_is_the_tenant_a_default_profile_was_made_for(self, roles: list[Mock]):
        roles.append(_role("acme", _INBOX_ADMIN))
        await _profile(default_for_tenant_id="globex")

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == "globex"

    async def test_is_matched_by_rule_not_by_role_name(self, roles: list[Mock]):
        """Role names PascalCase the agent id, so two ids can share one, and an admin may give any role that name."""
        roles.append(_role("acme", "aihub.admin.agent.CronDemoAgent.other", name="InboxAdmin"))
        roles.append(_role("globex", _INBOX_ADMIN, name="Triage"))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == "globex"

    async def test_falls_back_when_no_tenant_holds_the_rule(self, caplog: pytest.LogCaptureFixture):
        """A profile seeded or created by a script gets no role of its own."""
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == _TENANT
        assert "CronDemoAgent/inbox" in caplog.text

    async def test_falls_back_when_several_tenants_hold_the_rule(
        self, roles: list[Mock], caplog: pytest.LogCaptureFixture
    ):
        roles.append(_role("acme", _INBOX_ADMIN))
        roles.append(_role("globex", _INBOX_ADMIN))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == _TENANT
        assert "acme, globex" in caplog.text

    async def test_reads_the_roles_and_the_tenants_once_for_every_profile(self, roles: list[Mock]):
        roles.append(_role("acme", _INBOX_ADMIN))
        await _profile("one")
        await _profile("two")

        await _run()

        RoleEntity.objects.assert_called_once()
        TenantMetadataEntity.objects.assert_called_once()


class TestATenantThatOnlyHoldsTheRule:
    """A tenant admin can put any rule into one of their roles, so a role alone must not claim another's profile."""

    async def test_is_not_the_schedules_tenant_when_its_ceiling_does_not_grant_the_profile(
        self, roles: list[Mock], ceilings: dict[str, list[str]], caplog: pytest.LogCaptureFixture
    ):
        ceilings["acme"] = ["aihub.user.>"]
        roles.append(_role("acme", _INBOX_ADMIN))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == _TENANT
        assert "CronDemoAgent/inbox" in caplog.text

    async def test_leaves_the_profile_to_the_one_tenant_whose_ceiling_grants_it(
        self, roles: list[Mock], ceilings: dict[str, list[str]]
    ):
        ceilings["acme"] = ["aihub.admin.agent.CronDemoAgent.other"]
        roles.append(_role("acme", _INBOX_ADMIN))
        roles.append(_role("globex", _INBOX_ADMIN))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == "globex"

    async def test_counts_a_ceiling_that_names_the_profile_itself(
        self, roles: list[Mock], ceilings: dict[str, list[str]]
    ):
        ceilings["acme"] = [_INBOX_ADMIN]
        roles.append(_role("acme", _INBOX_ADMIN))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == "acme"

    async def test_is_not_the_schedules_tenant_when_it_has_no_metadata(
        self, roles: list[Mock], ceilings: dict[str, list[str]]
    ):
        del ceilings["acme"]
        roles.append(_role("acme", _INBOX_ADMIN))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == _TENANT


class TestARoleWithoutATenant:
    """Saving requires a role's tenant, but a row written around MongoEngine may lack it."""

    async def test_is_ignored_next_to_a_tenants_role(self, roles: list[Mock]):
        roles.append(_role(None, _INBOX_ADMIN))
        roles.append(_role("acme", _INBOX_ADMIN))
        await _profile()

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == "acme"

    async def test_alone_does_not_stop_the_migration(self, roles: list[Mock]):
        roles.append(_role(None, _INBOX_ADMIN))
        await _profile()

        assert await _run() == ["CronDemoAgent/inbox"]

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.tenant_id == _TENANT


class TestTheProfilesThread:
    async def test_takes_the_schedules_name(self):
        """It was named "Scheduled runs" for the profile; it now belongs to the schedule and carries its name."""
        await _profile()
        agent = AgentInstanceRef(agent_class="CronDemoAgent", agent_id="inbox")
        await ThreadEntity.create_thread(
            "Scheduled runs", users=[], agents=[agent], thread_id=ThreadEntity.scheduled_thread_id(agent)
        )

        await _run()

        assert (await ThreadEntity.get(ThreadEntity.scheduled_thread_id(agent))).name == "Posteingang"

    async def test_is_renamed_after_a_start_that_died_between_the_insert_and_the_rename(self):
        """The schedule then exists already, and the profile still holds its cron, so the next start finishes it."""
        await _profile()
        agent = AgentInstanceRef(agent_class="CronDemoAgent", agent_id="inbox")
        await ThreadEntity.create_thread(
            "Scheduled runs", users=[], agents=[agent], thread_id=ThreadEntity.scheduled_thread_id(agent)
        )
        with patch.object(ThreadEntity, "rename_if_exists", side_effect=RuntimeError("API died")):
            with pytest.raises(RuntimeError):
                await _run()

        assert await _run() == []

        assert (await ThreadEntity.get(ThreadEntity.scheduled_thread_id(agent))).name == "Posteingang"

    async def test_takes_the_stored_name_if_an_admin_renamed_the_schedule_meanwhile(self):
        await _profile()
        agent = AgentInstanceRef(agent_class="CronDemoAgent", agent_id="inbox")
        await ThreadEntity.create_thread(
            "Scheduled runs", users=[], agents=[agent], thread_id=ThreadEntity.scheduled_thread_id(agent)
        )
        with patch.object(ThreadEntity, "rename_if_exists", side_effect=RuntimeError("API died")):
            with pytest.raises(RuntimeError):
                await _run()
        schedule = await ScheduleEntity.get(ScheduleEntity.migrated_schedule_id("CronDemoAgent", "inbox"))
        schedule.name = "Morning triage"
        await schedule.save()

        await _run()

        assert (await ThreadEntity.get(ThreadEntity.scheduled_thread_id(agent))).name == "Morning triage"


class TestAnInvalidCron:
    async def test_is_migrated_raw_rather_than_dropped(self):
        """Dropped, the admin would have no trace of a schedule they once configured."""
        await _profile(cron={**_HOURLY, "minute": "99"})

        await _run()

        [schedule] = await ScheduleEntity.find_all().to_list()
        assert schedule.cron["minute"] == "99"
        assert schedule.parsed_cron() is None
        assert "cron" not in (await _stored_profile()).config_data


class TestAnUnscheduledProfile:
    async def test_gets_no_schedule_but_loses_its_blank_cron(self):
        await _profile(cron={key: "" for key in _HOURLY})

        assert await _run() == []

        assert await ScheduleEntity.count() == 0
        assert "cron" not in (await _stored_profile()).config_data

    async def test_without_a_cron_is_left_alone(self):
        await _profile(cron=None)

        assert await _run() == []
        assert (await _stored_profile()).config_data == {"system_prompt": "hi"}


class TestRunningAgain:
    async def test_the_next_start_changes_nothing(self):
        await _profile()
        await _run()

        assert await _run() == []
        assert await ScheduleEntity.count() == 1

    async def test_replicas_racing_leave_one_schedule_per_profile(self):
        await _profile("one")
        await _profile("two")

        created = await asyncio.gather(*(_run() for _ in range(4)), return_exceptions=True)

        assert [result for result in created if isinstance(result, BaseException)] == []
        assert sorted(item for result in created for item in result) == ["CronDemoAgent/one", "CronDemoAgent/two"]
        assert await ScheduleEntity.count() == 2

    async def test_a_profile_saved_meanwhile_keeps_its_new_config_and_is_retried_next_start(self):
        """The key is removed only while the profile still holds what was read."""
        profile = await _profile()
        await _run()
        profile = await _stored_profile()
        profile.config_data = {**profile.config_data, "cron": _HOURLY, "system_prompt": "edited"}
        await profile.save_changes()

        await _run()

        assert (await _stored_profile()).config_data == {"system_prompt": "edited"}
        assert await ScheduleEntity.count() == 1
