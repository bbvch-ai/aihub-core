"""A scoped API token gets back only the events of agents within its scope, in the response of the run it starts.

A post answers with every event published in the run's display, and an agent that hands part of its run to a
sub-agent shares that display with it. The simulated agent below does so: before its own answer, a sub-agent outside
the token's scope speaks in the same display. Asserted through HTTP, for the agent stream and the chat completions,
so a handler that stops filtering fails here.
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
from swiss_ai_hub.core.events.agent import ChunkEvent, ControlEvent
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.topics.agents import AgentInstanceTopic

from swiss_ai_hub.api.routes.agent.agent_controller import AgentController
from swiss_ai_hub.api.routes.openai.openai_controller import OpenaiController
from swiss_ai_hub.api.runners.simulation.agent.simulated_agent_api_test_runner import SimulatedAgentApiTestRunner

AGENT_CLASS = "stream_scope_agent"
AGENT_ID = "stream_scope_agent_1"
SUB_AGENT_CLASS = "stream_scope_sub_agent"
SUB_AGENT_ID = "stream_scope_sub_agent_1"
SUB_AGENT_TEXT = "Said by the sub-agent outside the scope"
CALLER_HEADER = "X-Test-Caller"

UNSCOPED = "unscoped"
IN_SCOPE = "in-scope"
_SCOPES = {
    UNSCOPED: None,
    IN_SCOPE: ["aihub.user.service.>", f"aihub.user.agent.{AGENT_CLASS}.{AGENT_ID}"],
}


class _ScopedAuthHandler(AuthHandler):
    """Signs in one user, limited to the scope of whichever caller the request names."""

    async def __call__(self, request: Request) -> UserIdentity:
        return await self.authenticate_token("", request)

    async def authenticate_token(self, token_str: str, request: Request | None = None) -> UserIdentity:
        return UserIdentity(
            id="stream-scope-user",
            name="stream-scope-user",
            email="stream-scope-user@example.com",
            roles=["AIHubUser"],
            acting_within_tenant=TenantIdentity(id="tenant-a", name="tenant-a", access_rules=["aihub.admin.>"]),
            token_scope=_SCOPES[request.headers[CALLER_HEADER]],
        )


class _DelegatingAgentRunner(SimulatedAgentApiTestRunner):
    """An agent that hands part of its run to a sub-agent sharing its display, as agent-in-the-loop does by default."""

    def __init__(self, sub_agent: SimulatedAgentApiTestRunner):
        super().__init__(agent_class=AGENT_CLASS, agent_id=AGENT_ID)
        self.sub_agent = sub_agent

    async def simulate_agent(self, event: ControlEvent, topic: AgentInstanceTopic) -> None:
        if event.is_start_event:
            await self.sub_agent.publish_event(ChunkEvent(content=SUB_AGENT_TEXT, model_name="sub-agent"), topic)
        await super().simulate_agent(event, topic)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def api_client() -> AsyncGenerator[AsyncClient]:
    auth = _ScopedAuthHandler()
    sub_agent = SimulatedAgentApiTestRunner(
        agent_class=SUB_AGENT_CLASS, agent_id=SUB_AGENT_ID
    ).with_simple_chunk_events()
    runner = _DelegatingAgentRunner(sub_agent).with_simple_chunk_events()
    runner.mount(AgentController(auth=auth).get_agent_instance())
    runner.mount(OpenaiController(auth=auth).chat_completion_with_assistants())
    await sub_agent.start_simulation()
    await runner.start_simulation()
    app = runner.create_app()
    async with LifespanManager(app) as lifespan:
        await runner.create_agent_config_in_db()
        async with AsyncClient(
            transport=ASGITransport(app=lifespan.app), base_url="http://test/api/v1/active"
        ) as client:
            yield client
    await runner.stop_simulation()
    await sub_agent.stop_simulation()


@pytest.fixture(autouse=True)
def _rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RoleEntity, "get_access_rules_for_roles", lambda roles, tenant_id: {"aihub.user.>"})


async def _agent_stream(client: AsyncClient, caller: str) -> Response:
    return await client.post(
        f"/agents/classes/{AGENT_CLASS}/instances/{AGENT_ID}/StartEvent/stream",
        json={},
        headers={CALLER_HEADER: caller},
    )


async def _chat_completion(client: AsyncClient, caller: str, *, stream: bool) -> Response:
    return await client.post(
        "/openai/chat/completions",
        json={
            "model": f"{AGENT_CLASS}/{AGENT_ID}",
            "messages": [{"role": "user", "content": "Hello!"}],
            "stream": stream,
            "metadata": {"thread_id": str(ObjectId()), "display_id": str(ObjectId())},
        },
        headers={CALLER_HEADER: caller},
    )


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize(("caller", "sees_sub_agent"), [(UNSCOPED, True), (IN_SCOPE, False)])
async def test_the_agent_stream_holds_back_a_sub_agent_outside_the_scope(api_client, caller, sees_sub_agent):
    response = await _agent_stream(api_client, caller)

    assert response.status_code == 200, response.text
    assert "Second chunk" in response.text
    assert (SUB_AGENT_TEXT in response.text) is sees_sub_agent


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("stream", [True, False], ids=["stream", "json"])
@pytest.mark.parametrize(("caller", "sees_sub_agent"), [(UNSCOPED, True), (IN_SCOPE, False)])
async def test_the_chat_answer_holds_back_a_sub_agent_outside_the_scope(api_client, caller, sees_sub_agent, stream):
    response = await _chat_completion(api_client, caller, stream=stream)

    assert response.status_code == 200, response.text
    assert "Second chunk" in response.text
    assert (SUB_AGENT_TEXT in response.text) is sees_sub_agent
