"""Live events reach a scoped API token only for the threads it may read, and only with the event service in scope."""

import time

import pytest
from bson import ObjectId
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent import ChunkEvent
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user
from swiss_ai_hub.core.topic_managers.agents.agent_topic_manager import AgentTopicManager
from swiss_ai_hub.core.topics.agents import AgentInstanceTopic

from swiss_ai_hub.api.routes.event.event_controller import EventController
from swiss_ai_hub.api.sockets.manager.web_socket_manager import WebSocketManager

HR_BOT = ("RAGAgent", "hr-bot")
FINANCE_BOT = ("RAGAgent", "finance-bot")
HR_BOT_SCOPE = ["aihub.user.service.event", "aihub.user.agent.RAGAgent.hr-bot"]
USER_ID = "user-1"


class _FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)


def _topic(agent: tuple[str, str] = HR_BOT) -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class=agent[0],
        agent_id=agent[1],
        thread_id=str(ObjectId()),
        display_id=str(ObjectId()),
        run_id=str(ObjectId()),
        event_type=AgentTopicManager.DISPLAY_EVENT,
        event_name="ChunkEvent",
        event_id=str(ObjectId()),
    )


async def _connected(manager: WebSocketManager, token_scope: list[str] | None) -> _FakeWebSocket:
    websocket = _FakeWebSocket()
    await manager.connect(websocket, USER_ID, "en", token_scope)
    return websocket


class TestScopedConnections:
    @pytest.mark.asyncio
    async def test_a_thread_within_the_scope_reaches_every_connection(self) -> None:
        manager = WebSocketManager()
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        await manager.send_agent_event(ChunkEvent(content="hi", model_name="m"), _topic(), USER_ID, [HR_BOT])

        assert (len(scoped.sent), len(unscoped.sent)) == (1, 1)

    @pytest.mark.asyncio
    async def test_a_thread_holding_an_agent_outside_the_scope_skips_the_scoped_connection(self) -> None:
        """The event's own agent is in scope, but the thread also holds one that is not, so the token cannot read it."""
        manager = WebSocketManager()
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        await manager.send_agent_event(
            ChunkEvent(content="hi", model_name="m"), _topic(), USER_ID, [HR_BOT, FINANCE_BOT]
        )

        assert (len(scoped.sent), len(unscoped.sent)) == (0, 1)

    @pytest.mark.asyncio
    async def test_an_event_from_an_agent_outside_the_scope_skips_the_scoped_connection(self) -> None:
        """Its agent is not stored on the thread (a switched chat, a sub-agent, or the thread cache is stale)."""
        manager = WebSocketManager()
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        await manager.send_agent_event(ChunkEvent(content="hi", model_name="m"), _topic(FINANCE_BOT), USER_ID, [HR_BOT])

        assert (len(scoped.sent), len(unscoped.sent)) == (0, 1)

    @pytest.mark.asyncio
    async def test_a_disconnected_scope_is_forgotten(self) -> None:
        manager = WebSocketManager()
        scoped = await _connected(manager, HR_BOT_SCOPE)

        await manager.disconnect(scoped, USER_ID)

        assert manager.connection_token_scopes == {}


class _TokenScopeAuthHandler(AuthHandler):
    """The token string is the comma-separated scope; ``unscoped`` signs in without one."""

    async def __call__(self, request: Request) -> UserIdentity:
        raise NotImplementedError

    async def authenticate_token(self, token: str, request: Request | None = None) -> UserIdentity:
        user = fake_user()
        user.token_scope = None if token == "unscoped" else token.split(",")
        return user


def _client(manager: WebSocketManager) -> TestClient:
    app = FastAPI()
    EventController(auth=_TokenScopeAuthHandler()).ws().mount(app, runner=None)
    app.state.ws_manager = manager
    return TestClient(app)


class TestWebSocketEndpoint:
    def test_a_token_without_the_event_service_in_scope_is_closed(self) -> None:
        manager = WebSocketManager()

        with _client(manager).websocket_connect("/active/events/ws") as websocket:
            websocket.send_json({"token": "Bearer aihub.user.service.agent,aihub.user.agent.RAGAgent.hr-bot"})
            with pytest.raises(WebSocketDisconnect) as closed:
                websocket.receive_json()

        assert closed.value.code == 4003
        assert manager.active_connections == {}

    @pytest.mark.parametrize("token", ["unscoped", ",".join(HR_BOT_SCOPE)])
    def test_a_token_with_the_event_service_in_scope_is_connected_with_its_scope(self, token: str) -> None:
        manager = WebSocketManager()

        with _client(manager).websocket_connect("/active/events/ws") as websocket:
            websocket.send_json({"token": f"Bearer {token}"})
            connection = _await_single_connection(manager)
            recorded_scope = manager.connection_token_scopes.get(connection)

        assert recorded_scope == (None if token == "unscoped" else HR_BOT_SCOPE)


def _await_single_connection(manager: WebSocketManager) -> object:
    """The test client hands the handshake to the app's thread, so the connection is registered a moment later."""
    deadline = time.monotonic() + 5
    while not manager.active_connections:
        assert time.monotonic() < deadline, "the WebSocket was never registered"
        time.sleep(0.01)
    (connections,) = manager.active_connections.values()
    (connection,) = connections
    return connection
