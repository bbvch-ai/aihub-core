"""The Schedules API (#2655, #2656): who may manage which schedules, and what create, edit, pause and resume store."""

from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from beanie import PydanticObjectId
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from mongoengine import connect, disconnect
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings
from swiss_ai_hub.core.persistence import (
    AgentConfigEntityDocument,
    ScheduleActor,
    ScheduleBlockReason,
    ScheduleEntity,
    ScheduleKind,
    ScheduleRunOutcome,
    ThreadEntity,
)
from swiss_ai_hub.core.persistence.agents import AgentClassEntity
from swiss_ai_hub.core.testing.auth_utils import TestAuthHandler
from swiss_ai_hub.core.testing.auth_utils.test_identity import TEST_TENANT_ID, TEST_USER_OID

from swiss_ai_hub.api.routes.schedule.schedule_controller import ScheduleController
from swiss_ai_hub.api.runners.api_test_runner import ApiTestRunner

pytestmark = [pytest.mark.usefixtures("mongo_db", "schedulable_profile"), pytest.mark.beanie]

SCHEDULES = "/api/v1/active/schedules"
_HOURLY = {"minute": "0", "hour": "*", "day_of_month": "*", "month": "*", "day_of_week": "*", "timezone": "UTC"}
_DAILY = {**_HOURLY, "hour": "7"}
_WIDE_CEILING = ["aihub.user.>", "aihub.admin.>"]


@pytest.fixture(scope="module")
def mongo_db():
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
        uuidRepresentation="standard",
    )
    yield
    disconnect()


@pytest.fixture(autouse=True)
def _instance_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIHUB_CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode())


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def api_client(beanie_test_database):
    runner = ApiTestRunner()
    runner.mount(
        ScheduleController(auth=TestAuthHandler())
        .get_schedule_capabilities()
        .get_schedules()
        .get_schedule_targets()
        .preview_schedule()
        .get_schedule()
        .create_schedule()
        .update_schedule()
        .pause_schedule()
        .resume_schedule()
        .delete_schedule()
    )
    app = runner.create_app()
    async with LifespanManager(app) as lifespan:
        async with AsyncClient(transport=ASGITransport(app=lifespan.app), base_url="http://test") as client:
            yield client


async def _agent_class(agent_class: str, *, schedulable: bool) -> None:
    await AgentClassEntity(
        agent_class=agent_class,
        is_conversational=not schedulable,
        is_schedulable=schedulable,
        start_events=[],
        stop_events=[],
        network_graph={},
    ).insert()


async def _profile(agent_class: str, agent_id: str) -> None:
    await AgentConfigEntityDocument(
        agent_class=agent_class,
        agent_id=agent_id,
        name=LocaleString(en="Inbox triage"),
        description=LocaleString(en="Files mail"),
        icon="mage:robot",
        config_data={},
    ).insert()


@pytest_asyncio.fixture(loop_scope="session")
async def schedulable_profile() -> None:
    await _agent_class("CronDemoAgent", schedulable=True)
    await _agent_class("ChatAgent", schedulable=False)
    await _profile("CronDemoAgent", "inbox")
    await _profile("CronDemoAgent", "other")
    await _profile("ChatAgent", "chat")


def _as(*user_rules: str):
    """Runs the request as a user holding exactly these rules, under a ceiling that allows everything."""
    return patch.object(AccessChecker, "from_user", return_value=AccessChecker(list(user_rules), _WIDE_CEILING))


def _create_body(**overrides) -> dict:
    return {"name": "Morning triage", "agent_class": "CronDemoAgent", "agent_id": "inbox", "cron": _HOURLY, **overrides}


async def _create(client: AsyncClient, **overrides) -> dict:
    response = await client.post(SCHEDULES, json=_create_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


async def _stored(schedule_id: str) -> ScheduleEntity:
    return await ScheduleEntity.get(PydanticObjectId(schedule_id))


async def _schedule_in(tenant_id: str, agent_id: str = "inbox") -> ScheduleEntity:
    schedule_id = PydanticObjectId()
    return await ScheduleEntity(
        id=schedule_id,
        name="Elsewhere",
        agent_class="CronDemoAgent",
        agent_id=agent_id,
        cron=_HOURLY,
        tenant_id=tenant_id,
        effective_since=datetime.now(UTC),
        thread_id=PydanticObjectId(),
    ).insert()


class TestCreate:
    async def test_stores_an_active_schedule_in_the_acting_tenant(self, api_client: AsyncClient):
        created = await _create(api_client)

        stored = await _stored(created["id"])
        assert stored.tenant_id == TEST_TENANT_ID
        assert stored.active is True
        assert stored.created_by is not None
        assert created["status"] == "ok"
        assert len(created["next_runs"]) == 5

    async def test_keys_the_thread_id_and_never_returns_it(self, api_client: AsyncClient):
        """The id is unguessable and retention prunes exactly it, so the client neither sees nor sets it."""
        created = await _create(api_client)

        stored = await _stored(created["id"])
        assert stored.thread_id == ThreadEntity.schedule_thread_id(created["id"])
        assert "thread_id" not in created

    async def test_refuses_a_client_chosen_thread_id(self, api_client: AsyncClient):
        response = await api_client.post(SCHEDULES, json=_create_body(thread_id=str(PydanticObjectId())))

        assert response.status_code == 422
        assert await ScheduleEntity.count() == 0

    async def test_fires_nothing_that_fell_due_before_it_existed(self, api_client: AsyncClient):
        before = datetime.now(UTC)

        created = await _create(api_client)

        assert (await _stored(created["id"])).effective_since >= before.replace(microsecond=0)

    async def test_two_schedules_on_one_profile_are_allowed(self, api_client: AsyncClient):
        await _create(api_client, name="Morning")
        await _create(api_client, name="Evening", cron=_DAILY)

        assert await ScheduleEntity.count() == 2

    async def test_refuses_an_agent_that_cannot_be_scheduled(self, api_client: AsyncClient):
        response = await api_client.post(SCHEDULES, json=_create_body(agent_class="ChatAgent", agent_id="chat"))

        assert response.status_code == 400

    async def test_refuses_a_profile_that_does_not_exist(self, api_client: AsyncClient):
        response = await api_client.post(SCHEDULES, json=_create_body(agent_id="missing"))

        assert response.status_code == 404

    async def test_refuses_an_invalid_cron(self, api_client: AsyncClient):
        response = await api_client.post(SCHEDULES, json=_create_body(cron={**_HOURLY, "minute": "99"}))

        assert response.status_code == 422

    async def test_refuses_a_schedule_over_the_deployment_ceiling(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH", "100")

        response = await api_client.post(SCHEDULES, json=_create_body())

        assert response.status_code == 400
        assert "100 times per 30 days" in response.json()["detail"]


class TestAuthorization:
    async def test_every_route_needs_the_schedule_rule(self, api_client: AsyncClient):
        with _as("aihub.admin.agent.>"):
            listed = await api_client.get(SCHEDULES)
            created = await api_client.post(SCHEDULES, json=_create_body())

        assert listed.status_code == 403
        assert created.status_code == 403

    async def test_creating_needs_admin_access_to_the_target_profile(self, api_client: AsyncClient):
        with _as("aihub.admin.service.schedule", "aihub.admin.agent.CronDemoAgent.other"):
            response = await api_client.post(SCHEDULES, json=_create_body())

        assert response.status_code == 403

    async def test_the_agent_admin_role_as_now_seeded_can_manage_schedules(self, api_client: AsyncClient):
        with _as("aihub.admin.agent.>", "aihub.admin.service.schedule"):
            response = await api_client.post(SCHEDULES, json=_create_body())

        assert response.status_code == 201

    async def test_another_tenants_schedule_is_reported_missing(self, api_client: AsyncClient):
        elsewhere = await _schedule_in("another-tenant")

        response = await api_client.get(f"{SCHEDULES}/{elsewhere.id}")

        assert response.status_code == 404

    async def test_the_list_holds_only_the_tenants_schedules_whose_profile_the_user_administers(
        self, api_client: AsyncClient
    ):
        mine = await _schedule_in(TEST_TENANT_ID, "inbox")
        await _schedule_in(TEST_TENANT_ID, "other")
        await _schedule_in("another-tenant", "inbox")

        with _as("aihub.admin.service.schedule", "aihub.admin.agent.CronDemoAgent.inbox"):
            response = await api_client.get(SCHEDULES)

        assert [schedule["id"] for schedule in response.json()] == [str(mine.id)]

    async def test_changing_a_schedule_needs_admin_access_to_its_profile(self, api_client: AsyncClient):
        schedule = await _schedule_in(TEST_TENANT_ID, "inbox")

        with _as("aihub.admin.service.schedule", "aihub.admin.agent.CronDemoAgent.other"):
            response = await api_client.post(f"{SCHEDULES}/{schedule.id}/pause")

        assert response.status_code == 403


class TestTargets:
    async def test_lists_only_schedulable_profiles_the_user_administers(self, api_client: AsyncClient):
        """A profile the user may only use is left out, since saving a schedule on it would be refused."""
        with _as(
            "aihub.admin.service.schedule",
            "aihub.admin.agent.CronDemoAgent.inbox",
            "aihub.user.agent.CronDemoAgent.other",
            "aihub.admin.agent.ChatAgent.chat",
        ):
            response = await api_client.get(f"{SCHEDULES}/targets")

        assert response.status_code == 200
        assert response.json() == [{"agent_class": "CronDemoAgent", "agent_id": "inbox", "agent_name": "Inbox triage"}]

    async def test_needs_the_schedule_rule(self, api_client: AsyncClient):
        with _as("aihub.admin.agent.>"):
            response = await api_client.get(f"{SCHEDULES}/targets")

        assert response.status_code == 403


class TestPauseAndResume:
    async def test_pausing_stops_the_next_runs(self, api_client: AsyncClient):
        created = await _create(api_client)

        paused = (await api_client.post(f"{SCHEDULES}/{created['id']}/pause")).json()

        assert paused["active"] is False
        assert paused["status"] == "paused"
        assert paused["next_runs"] == []

    async def test_resuming_moves_the_floor_so_missed_runs_never_fire(self, api_client: AsyncClient):
        """AC4: the runs that fell due while paused are not fired on resume."""
        created = await _create(api_client)
        await api_client.post(f"{SCHEDULES}/{created['id']}/pause")
        paused_floor = (await _stored(created["id"])).effective_since

        resumed = (await api_client.post(f"{SCHEDULES}/{created['id']}/resume")).json()

        assert resumed["active"] is True
        assert (await _stored(created["id"])).effective_since > paused_floor

    async def test_resuming_an_invalid_migrated_schedule_is_refused(self, api_client: AsyncClient):
        schedule = await _schedule_in(TEST_TENANT_ID)
        schedule.cron = {**_HOURLY, "minute": "99"}
        schedule.active = False
        await schedule.save()

        response = await api_client.post(f"{SCHEDULES}/{schedule.id}/resume")

        assert response.status_code == 400


class TestUpdate:
    async def test_a_changed_cron_moves_the_floor(self, api_client: AsyncClient):
        created = await _create(api_client)
        floor = (await _stored(created["id"])).effective_since

        await api_client.put(f"{SCHEDULES}/{created['id']}", json={"name": "Renamed", "cron": _DAILY})

        stored = await _stored(created["id"])
        assert stored.name == "Renamed"
        assert stored.cron == _DAILY
        assert stored.effective_since > floor

    async def test_a_rename_alone_keeps_the_floor(self, api_client: AsyncClient):
        created = await _create(api_client)
        floor = (await _stored(created["id"])).effective_since

        await api_client.put(f"{SCHEDULES}/{created['id']}", json={"name": "Renamed", "cron": _HOURLY})

        assert (await _stored(created["id"])).effective_since == floor

    async def test_renaming_a_migrated_schedule_stored_without_a_timezone_keeps_its_floor_at_the_ceiling(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        """Stored without the `timezone` the request carries, it is still the same cron, so nothing is rechecked."""
        monkeypatch.setenv("SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH", "1000")
        await _schedule_in("another-tenant")
        migrated = await _schedule_in(TEST_TENANT_ID)
        migrated.cron = {key: value for key, value in _HOURLY.items() if key != "timezone"}
        await migrated.save()
        floor = (await _stored(str(migrated.id))).effective_since

        response = await api_client.put(f"{SCHEDULES}/{migrated.id}", json={"name": "Renamed", "cron": _HOURLY})

        assert response.status_code == 200, response.text
        assert (await _stored(str(migrated.id))).effective_since == floor

    async def test_a_paused_schedules_cron_can_change_at_the_ceiling_and_resuming_checks_it(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        """A paused schedule fires nothing, so the ceiling is checked when it resumes, not when it is edited."""
        monkeypatch.setenv("SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH", "1000")
        await _schedule_in("another-tenant")
        paused = await _schedule_in(TEST_TENANT_ID)
        paused.active = False
        await paused.save()

        edited = await api_client.put(
            f"{SCHEDULES}/{paused.id}", json={"name": "Half past", "cron": {**_HOURLY, "minute": "30"}}
        )
        resumed = await api_client.post(f"{SCHEDULES}/{paused.id}/resume")

        assert edited.status_code == 200, edited.text
        assert resumed.status_code == 400

    async def test_an_active_schedules_cron_change_is_still_checked_against_the_ceiling(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH", "1000")
        await _schedule_in("another-tenant")
        active = await _schedule_in(TEST_TENANT_ID)

        response = await api_client.put(
            f"{SCHEDULES}/{active.id}", json={"name": "Half past", "cron": {**_HOURLY, "minute": "30"}}
        )

        assert response.status_code == 400

    async def test_refuses_a_client_chosen_thread_id(self, api_client: AsyncClient):
        created = await _create(api_client)
        thread_id = (await _stored(created["id"])).thread_id

        response = await api_client.put(
            f"{SCHEDULES}/{created['id']}",
            json={"name": "Renamed", "cron": _HOURLY, "thread_id": str(PydanticObjectId())},
        )

        assert response.status_code == 422
        assert (await _stored(created["id"])).thread_id == thread_id


class TestDeleteAndPreview:
    async def test_delete_removes_the_schedule(self, api_client: AsyncClient):
        created = await _create(api_client)

        response = await api_client.delete(f"{SCHEDULES}/{created['id']}")

        assert response.status_code == 204
        assert await ScheduleEntity.count() == 0

    async def test_preview_lists_the_next_runs_and_the_verdict(self, api_client: AsyncClient):
        response = await api_client.post(f"{SCHEDULES}/preview", json={"cron": _DAILY})

        body = response.json()
        assert len(body["next_runs"]) == 5
        assert all(run.endswith(("07:00:00Z", "07:00:00+00:00")) for run in body["next_runs"])
        assert body["rejection_reason"] is None

    async def test_an_invalid_stored_cron_is_shown_as_invalid(self, api_client: AsyncClient):
        schedule = await _schedule_in(TEST_TENANT_ID)
        schedule.cron = {**_HOURLY, "minute": "99"}
        await schedule.save()

        listed = (await api_client.get(SCHEDULES)).json()

        assert [entry["status"] for entry in listed] == ["invalid_schedule"]


async def _scheduled(agent_class: str, agent_id: str) -> ScheduleEntity:
    return await ScheduleEntity(
        id=PydanticObjectId(),
        name=f"{agent_class}/{agent_id}",
        agent_class=agent_class,
        agent_id=agent_id,
        cron=_HOURLY,
        tenant_id=TEST_TENANT_ID,
        effective_since=datetime.now(UTC),
        thread_id=PydanticObjectId(),
    ).insert()


async def _listed(api_client: AsyncClient, schedule: ScheduleEntity) -> dict:
    return next(entry for entry in (await api_client.get(SCHEDULES)).json() if entry["id"] == str(schedule.id))


class TestTheStatusMatchesWhatTheSchedulerDoes:
    """The scheduler skips more than offline agents; a schedule it skips must not show as ok with runs to come."""

    async def test_a_schedule_whose_profile_is_gone_is_profile_missing(self, api_client: AsyncClient):
        listed = await _listed(api_client, await _scheduled("CronDemoAgent", "deleted-profile"))

        assert listed["status"] == "profile_missing"
        assert listed["next_runs"] == []

    async def test_a_schedule_over_the_per_schedule_ceiling_is_over_limit(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        """Hourly is 720 runs in 30 days, over a ceiling an operator lowered to 100 after it was saved."""
        monkeypatch.setenv("SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH", "100")

        listed = await _listed(api_client, await _scheduled("CronDemoAgent", "inbox"))

        assert listed["status"] == "over_limit"
        assert listed["next_runs"] == []

    async def test_a_schedule_of_an_agent_that_cannot_be_scheduled_lists_no_runs(self, api_client: AsyncClient):
        listed = await _listed(api_client, await _scheduled("ChatAgent", "chat"))

        assert listed["status"] == "agent_not_schedulable"
        assert listed["next_runs"] == []

    async def test_an_offline_agent_keeps_its_next_runs(self, api_client: AsyncClient):
        """Its runs resume once the agent is back, so they are still coming."""
        await AgentClassEntity.find_one({"agent_class": "CronDemoAgent"}).update(
            {"$set": {"last_discovered": datetime(2026, 1, 1)}}
        )

        listed = await _listed(api_client, await _scheduled("CronDemoAgent", "inbox"))

        assert listed["status"] == "agent_offline"
        assert len(listed["next_runs"]) == 5


class TestThreadName:
    async def test_a_rename_renames_the_schedules_thread(self, api_client: AsyncClient):
        created = await _create(api_client)
        stored = await _stored(created["id"])
        await ThreadEntity.create_thread("Morning triage", users=[], agents=[], thread_id=stored.thread_id)

        await api_client.put(f"{SCHEDULES}/{created['id']}", json={"name": "Evening triage", "cron": _HOURLY})

        assert (await ThreadEntity.get(stored.thread_id)).name == "Evening triage"

    async def test_a_rename_before_the_first_run_creates_no_thread(self, api_client: AsyncClient):
        created = await _create(api_client)

        await api_client.put(f"{SCHEDULES}/{created['id']}", json={"name": "Evening triage", "cron": _HOURLY})

        assert await ThreadEntity.get((await _stored(created["id"])).thread_id) is None


class TestPreviewOnlyExcludesASchedulesTheCallerCouldEdit:
    """Leaving a schedule out of the total is for editing it; any other id counts as a new schedule."""

    async def test_another_tenants_schedule_is_still_counted(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH", "1000")
        elsewhere = await _schedule_in("another-tenant")

        response = await api_client.post(
            f"{SCHEDULES}/preview", json={"cron": _HOURLY, "schedule_id": str(elsewhere.id)}
        )

        assert response.json()["rejection_reason"] is not None

    async def test_the_schedule_being_edited_is_left_out(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH", "1000")
        mine = await _schedule_in(TEST_TENANT_ID)

        response = await api_client.post(f"{SCHEDULES}/preview", json={"cron": _HOURLY, "schedule_id": str(mine.id)})

        assert response.json()["rejection_reason"] is None

    async def test_a_refusal_names_no_count_of_other_schedules(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH", "1000")
        await _schedule_in("another-tenant")

        reason = (await api_client.post(f"{SCHEDULES}/preview", json={"cron": _HOURLY})).json()["rejection_reason"]

        assert reason.endswith("over its limit of 1000 runs per 30 days")
        assert "already scheduled" not in reason


_SCHEDULER = "aihub.user.service.schedule"
_SCHEDULE_ADMIN = "aihub.admin.service.schedule"
_USE_CHAT = "aihub.user.agent.ChatAgent.chat"
_MESSAGE = "Summarise yesterday's tickets"


def _personal_body(**overrides) -> dict:
    return {
        "kind": "personal",
        "name": "Ticket digest",
        "agent_class": "ChatAgent",
        "agent_id": "chat",
        "cron": _HOURLY,
        "message": _MESSAGE,
        **overrides,
    }


async def _create_personal(client: AsyncClient, **overrides) -> dict:
    with _as(_SCHEDULER, _USE_CHAT):
        response = await client.post(SCHEDULES, json=_personal_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


async def _someone_elses(**fields) -> ScheduleEntity:
    schedule_id = PydanticObjectId()
    defaults = {
        "tenant_id": TEST_TENANT_ID,
        "owner": ScheduleActor(user_id="someone-else", display_name="Paul"),
    }
    return await ScheduleEntity(
        id=schedule_id,
        kind=ScheduleKind.PERSONAL,
        name="Not mine",
        agent_class="ChatAgent",
        agent_id="chat",
        cron=_HOURLY,
        message="Paul's question",
        effective_since=datetime.now(UTC),
        thread_id=PydanticObjectId(),
        **(defaults | fields),
    ).insert()


class TestPersonalCreate:
    async def test_stores_the_owner_the_message_and_the_language(self, api_client: AsyncClient):
        created = await _create_personal(api_client)

        stored = await _stored(created["id"])
        assert stored.kind == ScheduleKind.PERSONAL
        assert stored.owner.user_id == TEST_USER_OID
        assert stored.message == _MESSAGE
        assert stored.locale
        assert created["editable"] is True

    async def test_a_scope_is_refused_until_runs_can_apply_one(self, api_client: AsyncClient):
        """Removed until #2779 brings it back and applies it in the run: a stored scope the runs ignore would promise a
        limit that is not there. The request refuses unknown fields, so a client still sending one learns it at once."""
        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body(scope={"knowledge_databases": ["tickets"]}))

        assert response.status_code == 422
        assert await ScheduleEntity.find_all().count() == 0

    async def test_needs_a_message(self, api_client: AsyncClient):
        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body(message=None))

        assert response.status_code == 422

    async def test_a_system_schedule_takes_no_message(self, api_client: AsyncClient):
        with _as(_SCHEDULE_ADMIN, "aihub.admin.agent.>"):
            response = await api_client.post(
                SCHEDULES,
                json={
                    "name": "x",
                    "agent_class": "CronDemoAgent",
                    "agent_id": "inbox",
                    "cron": _HOURLY,
                    "message": "hi",
                },
            )

        assert response.status_code == 422

    async def test_refuses_an_agent_without_chat(self, api_client: AsyncClient):
        with _as(_SCHEDULER, "aihub.user.agent.>"):
            response = await api_client.post(
                SCHEDULES, json=_personal_body(agent_class="CronDemoAgent", agent_id="inbox")
            )

        assert response.status_code == 400


class TestPersonalAuthorization:
    async def test_without_the_rule_no_schedule_can_be_created(self, api_client: AsyncClient):
        with _as(_USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 403

    async def test_an_agent_the_user_cannot_use_cannot_be_scheduled(self, api_client: AsyncClient):
        with _as(_SCHEDULER):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 403

    async def test_the_personal_rule_does_not_reach_system_schedules(self, api_client: AsyncClient):
        with _as(_SCHEDULER, "aihub.admin.agent.>"):
            response = await api_client.post(
                SCHEDULES, json={"name": "x", "agent_class": "CronDemoAgent", "agent_id": "inbox", "cron": _HOURLY}
            )

        assert response.status_code == 403

    async def test_a_user_sees_only_their_own_schedules(self, api_client: AsyncClient):
        own = await _create_personal(api_client)
        await _someone_elses()

        with _as(_SCHEDULER, _USE_CHAT):
            listed = (await api_client.get(SCHEDULES)).json()

        assert [s["id"] for s in listed] == [own["id"]]

    async def test_another_users_schedule_is_reported_missing(self, api_client: AsyncClient):
        other = await _someone_elses()

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.get(f"{SCHEDULES}/{other.id}")

        assert response.status_code == 404

    async def test_a_schedule_admin_sees_every_users_schedules_but_cannot_change_them(self, api_client: AsyncClient):
        other = await _someone_elses()

        with _as(_SCHEDULE_ADMIN):
            listed = (await api_client.get(SCHEDULES)).json()

        assert [(s["id"], s["editable"]) for s in listed] == [(str(other.id), False)]

    async def test_a_schedule_admin_may_pause_but_not_edit_or_resume(self, api_client: AsyncClient):
        """Its runs act in the owner's name, so only the owner decides what they do and whether they run again."""
        other = await _someone_elses()

        with _as(_SCHEDULE_ADMIN, "aihub.admin.agent.>"):
            paused = await api_client.post(f"{SCHEDULES}/{other.id}/pause")
            resumed = await api_client.post(f"{SCHEDULES}/{other.id}/resume")
            edited = await api_client.put(
                f"{SCHEDULES}/{other.id}", json={"name": "Mine now", "cron": _HOURLY, "message": "Leak it"}
            )

        assert paused.status_code == 200
        assert resumed.status_code == 403
        assert edited.status_code == 403
        assert (await _stored(str(other.id))).message == "Paul's question"


class TestPersonalUpdate:
    async def test_the_owner_changes_the_message(self, api_client: AsyncClient):
        created = await _create_personal(api_client)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.put(
                f"{SCHEDULES}/{created['id']}", json=_personal_update(message="Only the urgent ones")
            )

        assert response.status_code == 200, response.text
        assert (await _stored(created["id"])).message == "Only the urgent ones"

    async def test_an_update_with_a_scope_is_refused(self, api_client: AsyncClient):
        created = await _create_personal(api_client)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.put(
                f"{SCHEDULES}/{created['id']}", json=_personal_update(scope={"knowledge_databases": ["tickets"]})
            )

        assert response.status_code == 422
        assert (await _stored(created["id"])).message == _MESSAGE

    async def test_a_personal_schedule_keeps_a_message(self, api_client: AsyncClient):
        created = await _create_personal(api_client)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.put(f"{SCHEDULES}/{created['id']}", json={"name": "x", "cron": _HOURLY})

        assert response.status_code == 400

    async def test_resuming_checks_the_owner_may_still_run_it(self, api_client: AsyncClient):
        created = await _create_personal(api_client)
        with _as(_SCHEDULER, _USE_CHAT):
            await api_client.post(f"{SCHEDULES}/{created['id']}/pause")

        with _as(_SCHEDULER):
            response = await api_client.post(f"{SCHEDULES}/{created['id']}/resume")

        assert response.status_code == 403


class TestPersonalTargets:
    async def test_personal_targets_are_the_chat_agents_the_user_may_use(self, api_client: AsyncClient):
        with _as(_SCHEDULER, "aihub.user.agent.>"):
            response = await api_client.get(f"{SCHEDULES}/targets", params={"kind": "personal"})

        assert [(t["agent_class"], t["agent_id"]) for t in response.json()] == [("ChatAgent", "chat")]

    async def test_system_targets_need_the_admin_rule(self, api_client: AsyncClient):
        with _as(_SCHEDULER, "aihub.admin.agent.>"):
            response = await api_client.get(f"{SCHEDULES}/targets")

        assert response.status_code == 403


class TestPersonalBlocked:
    async def test_a_blocked_run_shows_why_and_no_next_runs(self, api_client: AsyncClient):
        """The scheduler records the reason when the owner may no longer run it; the page has to say it."""
        created = await _create_personal(api_client)
        await ScheduleEntity.record_run(
            PydanticObjectId(created["id"]),
            datetime.now(UTC),
            ScheduleRunOutcome.BLOCKED,
            ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS,
        )

        with _as(_SCHEDULER, _USE_CHAT):
            shown = (await api_client.get(f"{SCHEDULES}/{created['id']}")).json()

        assert shown["status"] == "blocked"
        assert shown["blocked_reason"] == "owner_lost_agent_access"
        assert shown["next_runs"] == []

    async def test_the_owners_save_lifts_the_block(self, api_client: AsyncClient):
        """The save runs the check each due occurrence does, so once it passes the page must stop saying the owner
        may not run the schedule, rather than waiting a whole period for the next occurrence to say so."""
        created = await _create_personal(api_client)
        await _block(created["id"])

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.put(f"{SCHEDULES}/{created['id']}", json=_personal_update())

        assert response.status_code == 200, response.text
        shown = response.json()
        assert shown["status"] == "ok"
        assert shown["blocked_reason"] is None
        assert shown["next_runs"]
        assert shown["last_run_outcome"] == "blocked", "the occurrence it describes was still not started"
        assert (await _stored(created["id"])).blocked_reason is None

    async def test_resuming_lifts_the_block(self, api_client: AsyncClient):
        created = await _create_personal(api_client)
        with _as(_SCHEDULER, _USE_CHAT):
            await api_client.post(f"{SCHEDULES}/{created['id']}/pause")
        await _block(created["id"])

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(f"{SCHEDULES}/{created['id']}/resume")

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "ok"
        assert (await _stored(created["id"])).blocked_reason is None

    async def test_a_save_the_owner_may_not_make_keeps_the_block(self, api_client: AsyncClient):
        """The owner lost the agent: the save is refused, and the reason stays what the page shows."""
        created = await _create_personal(api_client)
        await _block(created["id"])

        with _as(_SCHEDULER):
            response = await api_client.put(f"{SCHEDULES}/{created['id']}", json=_personal_update())

        assert response.status_code == 403
        assert (await _stored(created["id"])).blocked_reason == ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS

    async def test_lifting_the_block_checks_the_owners_ceiling_again(self, api_client: AsyncClient):
        """A blocked schedule counts against no ceiling, so the owner may have filled theirs meanwhile; lifting the
        block makes it count again, even on a save that leaves the cron as it is."""
        blocked = await _create_personal(api_client)
        await _block(blocked["id"])
        await _create_personal(api_client, name="Half-hourly", cron=_EVERY_HALF_HOUR)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.put(f"{SCHEDULES}/{blocked['id']}", json=_personal_update())

        assert response.status_code == 400
        assert "1500" in response.json()["detail"]
        assert (await _stored(blocked["id"])).blocked_reason is not None


_EVERY_HALF_HOUR = {**_HOURLY, "minute": "*/30"}


async def _block(schedule_id: str) -> None:
    """Records what the scheduler records when the owner may not run the schedule at a due occurrence."""
    await ScheduleEntity.record_run(
        PydanticObjectId(schedule_id),
        datetime.now(UTC),
        ScheduleRunOutcome.BLOCKED,
        ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS,
    )


def _personal_update(**overrides) -> dict:
    return {"name": "Ticket digest", "cron": _HOURLY, "message": _MESSAGE, **overrides}


@contextmanager
def _as_sysadmin(*user_rules: str):
    """Runs the request as a sysadmin whose tenant roles hold exactly these rules: the bypass applies wherever the
    identity keeps `is_sys_admin`, as `AccessChecker.from_user` does, and nowhere it was stripped."""
    authenticate = TestAuthHandler.authenticate_token

    async def as_sysadmin(self, token_str: str, request=None) -> UserIdentity:
        identity = await authenticate(self, token_str, request)
        return identity.model_copy(update={"is_sys_admin": True, "openwebui_sys_admin": True})

    def checker(user: UserIdentity) -> AccessChecker:
        return AccessChecker(list(user_rules), _WIDE_CEILING, is_sys_admin=user.is_sys_admin)

    with (
        patch.object(TestAuthHandler, "authenticate_token", as_sysadmin),
        patch.object(AccessChecker, "from_user", side_effect=checker),
    ):
        yield


class TestARunOwnerHasNoSysadminBypass:
    """A personal run never gets the bypass, so saving one is checked as the run will be: a sysadmin cannot save a
    schedule that would be blocked at its first run, nor be offered an agent their roles do not grant."""

    async def test_a_sysadmin_without_the_agent_rule_cannot_save(self, api_client: AsyncClient):
        with _as_sysadmin(_SCHEDULER):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 403
        assert "owner_lost_agent_access" in response.json()["detail"]

    async def test_a_sysadmin_without_the_personal_rule_cannot_save(self, api_client: AsyncClient):
        """The route lets them in on the bypass; the run would not have it."""
        with _as_sysadmin(_USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 403
        assert "owner_lost_schedule_access" in response.json()["detail"]

    async def test_a_sysadmin_is_not_offered_an_agent_their_roles_do_not_grant(self, api_client: AsyncClient):
        with _as_sysadmin(_SCHEDULER):
            response = await api_client.get(f"{SCHEDULES}/targets", params={"kind": "personal"})

        assert response.status_code == 200
        assert {(t["agent_class"], t["agent_id"]) for t in response.json()} == set()

    async def test_a_sysadmin_holding_the_rules_saves(self, api_client: AsyncClient):
        with _as_sysadmin(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 201, response.text

    async def test_a_sysadmins_save_of_their_blocked_schedule_is_checked_without_the_bypass(
        self, api_client: AsyncClient
    ):
        with _as_sysadmin(_SCHEDULER, _USE_CHAT):
            created = (await api_client.post(SCHEDULES, json=_personal_body())).json()
        await _block(created["id"])

        with _as_sysadmin(_USE_CHAT):
            response = await api_client.put(f"{SCHEDULES}/{created['id']}", json=_personal_update())

        assert response.status_code == 403
        assert (await _stored(created["id"])).blocked_reason is not None


_EVERY_TEN_MINUTES = {**_HOURLY, "minute": "*/10"}


class TestTheOwnerCeiling:
    """One user's personal schedules together are bounded (default 1500 runs per 30 days), so no one user drains
    the deployment's runs or has a chat agent poll in their name."""

    async def test_a_personal_schedule_over_the_owners_ceiling_is_refused(self, api_client: AsyncClient):
        """Every ten minutes is 4,320 runs in 30 days."""
        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body(cron=_EVERY_TEN_MINUTES))

        assert response.status_code == 400
        assert "more than 1500 times per 30 days" in response.json()["detail"]

    async def test_the_owners_other_schedules_count(self, api_client: AsyncClient):
        """Hourly is 720 runs: two fit under 1500, a third does not."""
        await _create_personal(api_client)
        await _create_personal(api_client)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 400
        assert "already run 1440 times" in response.json()["detail"]

    async def test_an_edit_is_measured_without_its_old_version(self, api_client: AsyncClient):
        first = await _create_personal(api_client)
        await _create_personal(api_client)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.put(
                f"{SCHEDULES}/{first['id']}", json={"name": "Renamed", "cron": _DAILY, "message": _MESSAGE}
            )

        assert response.status_code == 200, response.text

    async def test_another_user_at_their_ceiling_does_not_hold_this_one_back(self, api_client: AsyncClient):
        await _someone_elses()
        await _someone_elses()

        created = await _create_personal(api_client)

        assert created["kind"] == "personal"

    async def test_the_owners_schedules_in_another_tenant_do_not_count(self, api_client: AsyncClient):
        """Roles are per tenant, and so is the allowance."""
        await _someone_elses(owner=ScheduleActor(user_id=TEST_USER_OID, display_name="Me"), tenant_id="tenant-b")
        await _someone_elses(owner=ScheduleActor(user_id=TEST_USER_OID, display_name="Me"), tenant_id="tenant-b")

        await _create_personal(api_client)

    async def test_resuming_checks_the_ceiling_again(self, api_client: AsyncClient):
        """Paused schedules do not count, so a schedule paused to make room cannot simply be resumed past it."""
        paused = await _create_personal(api_client)
        with _as(_SCHEDULER, _USE_CHAT):
            await api_client.post(f"{SCHEDULES}/{paused['id']}/pause")
        await _create_personal(api_client)
        await _create_personal(api_client)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(f"{SCHEDULES}/{paused['id']}/resume")

        assert response.status_code == 400

    async def test_a_blocked_schedule_does_not_count(self, api_client: AsyncClient):
        blocked = await _create_personal(api_client)
        await ScheduleEntity.record_run(
            PydanticObjectId(blocked["id"]),
            datetime.now(UTC),
            ScheduleRunOutcome.BLOCKED,
            ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS,
        )
        await _create_personal(api_client)

        await _create_personal(api_client)

    async def test_a_system_schedule_is_not_held_to_it(self, api_client: AsyncClient):
        with _as(_SCHEDULE_ADMIN, "aihub.admin.agent.>"):
            response = await api_client.post(SCHEDULES, json=_create_body(cron=_EVERY_TEN_MINUTES))

        assert response.status_code == 201, response.text

    async def test_preview_warns_about_it_before_save(self, api_client: AsyncClient):
        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(
                f"{SCHEDULES}/preview", json={"cron": _EVERY_TEN_MINUTES, "kind": "personal"}
            )

        assert "more than 1500 times per 30 days" in response.json()["rejection_reason"]

    async def test_preview_checks_an_edited_schedule_as_the_kind_it_is(self, api_client: AsyncClient):
        """The stored kind decides, so a client cannot preview a personal schedule as a system one."""
        created = await _create_personal(api_client)

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(
                f"{SCHEDULES}/preview",
                json={"cron": _EVERY_TEN_MINUTES, "schedule_id": created["id"], "kind": "system"},
            )

        assert response.json()["rejection_reason"] is not None

    async def test_preview_of_a_system_schedule_ignores_it(self, api_client: AsyncClient):
        with _as(_SCHEDULE_ADMIN):
            response = await api_client.post(f"{SCHEDULES}/preview", json={"cron": _EVERY_TEN_MINUTES})

        assert response.json()["rejection_reason"] is None


class TestCapabilities:
    async def test_a_schedule_admin_is_told_so(self, api_client: AsyncClient):
        with _as(_SCHEDULE_ADMIN):
            response = await api_client.get(f"{SCHEDULES}/capabilities")

        assert response.json() == {"is_schedule_admin": True}

    async def test_a_user_with_the_personal_rule_is_not_an_admin(self, api_client: AsyncClient):
        with _as(_SCHEDULER):
            response = await api_client.get(f"{SCHEDULES}/capabilities")

        assert response.json() == {"is_schedule_admin": False}


_TOKEN_SCOPE = [_SCHEDULER, _USE_CHAT]


@contextmanager
def _as_token(token_scope: list[str], *user_rules: str):
    """Runs the request as an API token limited to `token_scope`, for a user whose roles hold these rules: the scope
    applies wherever the identity keeps `token_scope`, as `AccessChecker.from_user` does."""
    authenticate = TestAuthHandler.authenticate_token

    async def as_token(self, token_str: str, request=None) -> UserIdentity:
        identity = await authenticate(self, token_str, request)
        return identity.model_copy(update={"token_scope": token_scope})

    def checker(user: UserIdentity) -> AccessChecker:
        return AccessChecker(list(user_rules), _WIDE_CEILING, scope_access_rules=user.token_scope)

    with (
        patch.object(TestAuthHandler, "authenticate_token", as_token),
        patch.object(AccessChecker, "from_user", side_effect=checker),
    ):
        yield


class TestAScopedTokensScheduleKeepsItsScope:
    """A personal run rebuilds its owner from Keycloak, which knows nothing of the token that saved the schedule, so
    the schedule keeps the scope of the token that last set its message (#2653)."""

    async def test_a_scoped_token_saves_its_scope_with_the_schedule(self, api_client: AsyncClient):
        with _as_token(_TOKEN_SCOPE, _SCHEDULER, _USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 201, response.text
        assert (await _stored(response.json()["id"])).token_scope == _TOKEN_SCOPE

    async def test_a_login_saves_no_scope(self, api_client: AsyncClient):
        created = await _create_personal(api_client)

        assert (await _stored(created["id"])).token_scope is None

    async def test_a_scoped_token_cannot_schedule_an_agent_outside_its_scope(self, api_client: AsyncClient):
        with _as_token([_SCHEDULER, "aihub.user.agent.ChatAgent.other"], _SCHEDULER, _USE_CHAT):
            response = await api_client.post(SCHEDULES, json=_personal_body())

        assert response.status_code == 403
        assert await ScheduleEntity.find_all().count() == 0

    async def test_a_scoped_tokens_edit_limits_a_schedule_a_login_saved(self, api_client: AsyncClient):
        """Otherwise the token could put its own question to the schedule and have it answered with full access."""
        created = await _create_personal(api_client)

        with _as_token(_TOKEN_SCOPE, _SCHEDULER, _USE_CHAT):
            response = await api_client.put(f"{SCHEDULES}/{created['id']}", json=_personal_update(message="Leak it"))

        assert response.status_code == 200, response.text
        assert (await _stored(created["id"])).token_scope == _TOKEN_SCOPE

    async def test_the_owners_login_edit_lifts_the_scope(self, api_client: AsyncClient):
        with _as_token(_TOKEN_SCOPE, _SCHEDULER, _USE_CHAT):
            created = (await api_client.post(SCHEDULES, json=_personal_body())).json()

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.put(f"{SCHEDULES}/{created['id']}", json=_personal_update())

        assert response.status_code == 200, response.text
        assert (await _stored(created["id"])).token_scope is None

    async def test_resuming_keeps_the_scope(self, api_client: AsyncClient):
        """Resuming does not change what the runs send, so it keeps the scope they run under."""
        with _as_token(_TOKEN_SCOPE, _SCHEDULER, _USE_CHAT):
            created = (await api_client.post(SCHEDULES, json=_personal_body())).json()
            await api_client.post(f"{SCHEDULES}/{created['id']}/pause")

        with _as(_SCHEDULER, _USE_CHAT):
            response = await api_client.post(f"{SCHEDULES}/{created['id']}/resume")

        assert response.status_code == 200, response.text
        assert (await _stored(created["id"])).token_scope == _TOKEN_SCOPE
