"""A scoped API token reaches only the threads whose agents all lie within its scope, through every thread endpoint.

The callers below are one and the same member, signed in without a scope, with a scope naming the threads' agent,
and with a scope naming another agent. Membership no longer decides alone: a thread that also holds an agent outside
the scope is refused, as is any change that would bring one in. Asserted through HTTP, so an endpoint that stops
asking ``ThreadAccess`` fails here.
"""

from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from bson import ObjectId
from fastapi import Request
from httpx import ASGITransport, AsyncClient, Response
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent import ChunkEvent
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import AgentInstanceRef, ThreadEntity, User
from swiss_ai_hub.core.topic_managers.agents.agent_topic_manager import AgentTopicManager

from swiss_ai_hub.api.routes.agent.agent_controller import AgentController
from swiss_ai_hub.api.routes.event.event_controller import EventController
from swiss_ai_hub.api.routes.event.event_service import EventService
from swiss_ai_hub.api.routes.thread.thread_controller import ThreadController
from swiss_ai_hub.api.routes.user.dto.minimal_user_dto import MinimalUserDTO
from swiss_ai_hub.api.routes.user.user_service import UserService
from swiss_ai_hub.api.runners.simulation.agent.simulated_agent_api_test_runner import SimulatedAgentApiTestRunner

AGENT_CLASS = "token_scope_agent"
AGENT_ID = "token_scope_agent_1"
OTHER_AGENT_ID = "token_scope_agent_2"
AGENT = AgentInstanceRef(agent_class=AGENT_CLASS, agent_id=AGENT_ID)
OTHER_AGENT = AgentInstanceRef(agent_class=AGENT_CLASS, agent_id=OTHER_AGENT_ID)
DISPLAY_ID = str(ObjectId())
SEND = f"/agents/classes/{AGENT_CLASS}/instances/{AGENT_ID}/StartEvent"
CALLER_HEADER = "X-Test-Caller"

MEMBER = "scope-member"
UNSCOPED = "unscoped"
IN_SCOPE = "in-scope"
OUT_OF_SCOPE = "out-of-scope"
_SCOPES = {
    UNSCOPED: None,
    IN_SCOPE: ["aihub.user.service.>", f"aihub.user.agent.{AGENT_CLASS}.{AGENT_ID}"],
    OUT_OF_SCOPE: ["aihub.user.service.>", f"aihub.user.agent.{AGENT_CLASS}.someone-else"],
}
_TENANT_CEILING = ["aihub.admin.>"]

READS = [
    ("GET", "/threads/{thread_id}", None),
    ("GET", "/threads/{thread_id}/open-chat-hitl", None),
    ("GET", "/events/agents/threads/{thread_id}", None),
    ("GET", f"/events/agents/displays/{DISPLAY_ID}/thread", None),
    ("GET", "/events/agents/timeseries/24h?thread_id={thread_id}", None),
]
CHANGES = [
    ("POST", "/threads/{thread_id}/agents", {"agent_class": AGENT_CLASS, "agent_id": AGENT_ID}),
    ("DELETE", f"/threads/{{thread_id}}/agents/{AGENT_CLASS}/{AGENT_ID}", None),
    ("POST", "/threads/{thread_id}/users", {"user_id": "someone"}),
    ("DELETE", f"/threads/{{thread_id}}/users/{MEMBER}", None),
]
POSTS = [
    ("POST", SEND + "?thread_id={thread_id}", {}),
    ("POST", SEND + "/stream?thread_id={thread_id}", {}),
]


class _ScopedMemberAuthHandler(AuthHandler):
    """Signs in the member, limited to the scope of whichever caller the request names."""

    async def __call__(self, request: Request) -> UserIdentity:
        return await self.authenticate_token("", request)

    async def authenticate_token(self, token_str: str, request: Request | None = None) -> UserIdentity:
        return UserIdentity(
            id=MEMBER,
            name=MEMBER,
            email=f"{MEMBER}@example.com",
            roles=["AIHubUser"],
            acting_within_tenant=TenantIdentity(id="tenant-a", name="tenant-a", access_rules=_TENANT_CEILING),
            token_scope=_SCOPES[request.headers[CALLER_HEADER]],
        )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def api_client() -> AsyncGenerator[AsyncClient]:
    auth = _ScopedMemberAuthHandler()
    runner = SimulatedAgentApiTestRunner(agent_class=AGENT_CLASS, agent_id=AGENT_ID).with_simple_chunk_events()
    runner.mount(AgentController(auth=auth).get_agent_instance().get_agent_instance_threads())
    runner.mount(
        ThreadController(auth=auth)
        .get_user_threads()
        .create_thread()
        .get_thread()
        .get_open_chat_hitl()
        .add_agent_to_thread()
        .remove_agent_from_thread()
        .add_user_to_thread()
        .remove_user_from_thread()
    )
    runner.mount(
        EventController(auth=auth)
        .get_agent_events_in_thread()
        .resolve_thread_for_display()
        .get_agent_event_timeseries()
    )
    await runner.start_simulation()
    app = runner.create_app()
    async with LifespanManager(app) as lifespan:
        await runner.create_agent_config_in_db()
        async with AsyncClient(
            transport=ASGITransport(app=lifespan.app), base_url="http://test/api/v1/active"
        ) as client:
            yield client
    await runner.stop_simulation()


@pytest.fixture(autouse=True)
def _rules_and_users(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RoleEntity, "get_access_rules_for_roles", lambda roles, tenant_id: {"aihub.user.>"})

    async def _user(user_oid: str) -> MinimalUserDTO:
        return MinimalUserDTO(id=user_oid, name=user_oid, email=f"{user_oid}@example.com")

    monkeypatch.setattr(UserService, "get_user_by_oid", staticmethod(_user))


async def _member_thread(monkeypatch: pytest.MonkeyPatch, *agents: AgentInstanceRef) -> ThreadEntity:
    thread = await ThreadEntity.create_thread("chat", users=[User(user_id=MEMBER)], agents=list(agents))
    monkeypatch.setattr(EventService, "thread_id_for_display", staticmethod(lambda display_id: str(thread.id)))
    return thread


@pytest_asyncio.fixture(loop_scope="module")
async def agent_thread(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[ThreadEntity]:
    thread = await _member_thread(monkeypatch, AGENT)
    yield thread
    await thread.delete()


@pytest_asyncio.fixture(loop_scope="module")
async def shared_thread(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[ThreadEntity]:
    """Also holds an agent without a stored configuration, which the thread DTO leaves out of its agents."""
    thread = await _member_thread(monkeypatch, AGENT, OTHER_AGENT)
    yield thread
    await thread.delete()


def _persist_display_event(thread: ThreadEntity, agent_class: str, agent_id: str) -> PersistedAgentEventEntity:
    display_event = ChunkEvent(content=f"from {agent_class}/{agent_id}", model_name="m")
    return PersistedAgentEventEntity(
        agent_class=agent_class,
        agent_id=agent_id,
        thread_id=str(thread.id),
        display_id=DISPLAY_ID,
        run_id=str(ObjectId()),
        event_id=display_event.event_id,
        event_type=AgentTopicManager.DISPLAY_EVENT,
        event_name=display_event.event_name,
        event_data=display_event.model_dump(mode="json"),
        event_parents=[display_event.event_name],
    ).save()


@pytest_asyncio.fixture(loop_scope="module")
async def switched_thread(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[ThreadEntity]:
    """Stores only its first agent, as a chat that switched agents does; the second agent's reply is an event."""
    thread = await _member_thread(monkeypatch, AGENT)
    event = _persist_display_event(thread, AGENT_CLASS, OTHER_AGENT_ID)
    yield thread
    event.delete()
    await thread.delete()


@pytest_asyncio.fixture(loop_scope="module")
async def chatted_thread(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[ThreadEntity]:
    """The member wrote in it: their messages are events of the UserAgent, under the member's own id."""
    thread = await _member_thread(monkeypatch, AGENT)
    events = [
        _persist_display_event(thread, PersistedAgentEventEntity.USER_AGENT_CLASS, MEMBER),
        _persist_display_event(thread, AGENT_CLASS, AGENT_ID),
    ]
    yield thread
    for event in events:
        event.delete()
    await thread.delete()


async def _call(client: AsyncClient, caller: str, endpoint: tuple, thread: ThreadEntity) -> Response:
    method, path, body = endpoint
    return await client.request(method, path.format(thread_id=thread.id), json=body, headers={CALLER_HEADER: caller})


async def _members_and_agents(thread: ThreadEntity) -> tuple[list[str], list[tuple[str, str]]]:
    stored = await ThreadEntity.get_thread_by_id(str(thread.id))
    return [user.user_id for user in stored.users], [(agent.agent_class, agent.agent_id) for agent in stored.agents]


async def _listed_ids(client: AsyncClient, caller: str, path: str) -> set[str]:
    response = await client.get(path, headers={CALLER_HEADER: caller}, params={"page_size": 100})
    assert response.status_code == 200, response.text
    return {thread["id"] for thread in response.json()["threads"]}


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("caller", [UNSCOPED, IN_SCOPE])
@pytest.mark.parametrize("endpoint", READS)
async def test_a_token_reaching_the_threads_agent_reads_it(api_client, agent_thread, caller, endpoint):
    response = await _call(api_client, caller, endpoint, agent_thread)

    assert response.status_code == 200, response.text


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("endpoint", READS + CHANGES + POSTS)
async def test_a_token_scoped_to_another_agent_is_refused_the_thread(api_client, agent_thread, endpoint):
    before = await _members_and_agents(agent_thread)

    response = await _call(api_client, OUT_OF_SCOPE, endpoint, agent_thread)

    assert response.status_code == 403, response.text
    assert await _members_and_agents(agent_thread) == before


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("endpoint", READS + CHANGES + POSTS)
async def test_a_token_missing_one_agent_of_the_thread_is_refused_it(api_client, shared_thread, endpoint):
    before = await _members_and_agents(shared_thread)

    response = await _call(api_client, IN_SCOPE, endpoint, shared_thread)

    assert response.status_code == 403, response.text
    assert await _members_and_agents(shared_thread) == before


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("endpoint", READS + CHANGES + POSTS)
async def test_a_token_is_refused_a_thread_where_an_agent_outside_its_scope_spoke(
    api_client, switched_thread, endpoint
):
    before = await _members_and_agents(switched_thread)

    response = await _call(api_client, IN_SCOPE, endpoint, switched_thread)

    assert response.status_code == 403, response.text
    assert await _members_and_agents(switched_thread) == before


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("endpoint", READS)
async def test_the_members_own_messages_do_not_put_a_thread_outside_the_scope(api_client, chatted_thread, endpoint):
    response = await _call(api_client, IN_SCOPE, endpoint, chatted_thread)

    assert response.status_code == 200, response.text


@pytest.mark.asyncio(loop_scope="module")
async def test_the_listing_shows_a_thread_the_member_wrote_in(api_client, chatted_thread):
    assert str(chatted_thread.id) in await _listed_ids(api_client, IN_SCOPE, "/threads/")


@pytest.mark.asyncio(loop_scope="module")
async def test_the_listing_hides_a_thread_where_an_agent_outside_the_scope_spoke(
    api_client, agent_thread, switched_thread
):
    in_scope = await _listed_ids(api_client, IN_SCOPE, "/threads/")
    unscoped = await _listed_ids(api_client, UNSCOPED, "/threads/")

    assert str(agent_thread.id) in in_scope
    assert str(switched_thread.id) not in in_scope
    assert str(switched_thread.id) in unscoped


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("endpoint", READS)
async def test_without_a_scope_the_member_reads_a_thread_with_any_agents(api_client, shared_thread, endpoint):
    response = await _call(api_client, UNSCOPED, endpoint, shared_thread)

    assert response.status_code == 200, response.text


@pytest.mark.asyncio(loop_scope="module")
async def test_bringing_an_agent_outside_the_scope_into_a_thread_is_refused(api_client, agent_thread):
    before = await _members_and_agents(agent_thread)
    other = {"agent_class": AGENT_CLASS, "agent_id": OTHER_AGENT_ID}

    added = await _call(api_client, IN_SCOPE, ("POST", "/threads/{thread_id}/agents", other), agent_thread)
    created = await _call(api_client, IN_SCOPE, ("POST", "/threads/", {"name": "x", "agents": [other]}), agent_thread)

    assert (added.status_code, created.status_code) == (403, 403), (added.text, created.text)
    assert await _members_and_agents(agent_thread) == before


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("path", ["/threads/", f"/agents/classes/{AGENT_CLASS}/instances/{AGENT_ID}/threads"])
async def test_listings_show_a_scoped_token_only_the_threads_within_its_scope(
    api_client, agent_thread, shared_thread, path
):
    in_scope = await _listed_ids(api_client, IN_SCOPE, path)
    unscoped = await _listed_ids(api_client, UNSCOPED, path)
    out_of_scope = await _listed_ids(api_client, OUT_OF_SCOPE, path) if path == "/threads/" else set()

    assert str(agent_thread.id) in in_scope
    assert str(shared_thread.id) not in in_scope
    assert {str(agent_thread.id), str(shared_thread.id)} <= unscoped
    assert not out_of_scope & {str(agent_thread.id), str(shared_thread.id)}


@pytest.mark.asyncio(loop_scope="module")
async def test_the_listing_count_matches_what_a_scoped_token_sees(api_client, agent_thread, shared_thread):
    response = await api_client.get(
        "/threads/", headers={CALLER_HEADER: IN_SCOPE}, params={"page_size": 100, "search": "chat"}
    )

    body = response.json()
    assert body["total"] == len(body["threads"])
    assert str(shared_thread.id) not in {thread["id"] for thread in body["threads"]}


@pytest.mark.asyncio(loop_scope="module")
async def test_a_status_filter_narrows_a_scoped_listing_and_its_count_alike(
    api_client, chatted_thread, switched_thread
):
    """Both threads ran to completion; only the one whose speakers all lie within the scope is listed and counted."""
    response = await api_client.get(
        "/threads/", headers={CALLER_HEADER: IN_SCOPE}, params={"page_size": 100, "status": "completed"}
    )

    body = response.json()
    listed = {thread["id"] for thread in body["threads"]}
    assert body["total"] == len(body["threads"])
    assert str(chatted_thread.id) in listed
    assert str(switched_thread.id) not in listed
