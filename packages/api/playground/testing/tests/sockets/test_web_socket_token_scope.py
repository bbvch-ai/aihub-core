"""Live events reach a scoped API token only for the threads it may read, and only with the event service in scope."""

import asyncio
import time
from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bson import ObjectId
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent import ChunkEvent
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import ThreadEntity
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user
from swiss_ai_hub.core.topic_managers.agents.agent_topic_manager import AgentTopicManager
from swiss_ai_hub.core.topics.agents import AgentInstanceTopic

from swiss_ai_hub.api.persistance.events.event_persister import EventPersister
from swiss_ai_hub.api.routes.event.event_controller import EventController
from swiss_ai_hub.api.sockets.manager.web_socket_manager import WebSocketManager
from swiss_ai_hub.api.sockets.sender import web_socket_sender
from swiss_ai_hub.api.sockets.sender.web_socket_sender import WebSocketSender

HR_BOT = ("RAGAgent", "hr-bot")
FINANCE_BOT = ("RAGAgent", "finance-bot")
HR_BOT_SCOPE = ["aihub.user.service.event", "aihub.user.agent.RAGAgent.hr-bot"]
FULL_ACCESS_SCOPE = ["aihub.admin.>"]
USER_ID = "user-1"
MEMBER_MESSAGE = (PersistedAgentEventEntity.USER_AGENT_CLASS, USER_ID)
THREAD_ID = str(ObjectId())


def _sender(manager: WebSocketManager) -> WebSocketSender:
    return WebSocketSender(manager, AsyncMock(spec=EventPersister))


class _FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)


async def _send_to_all(
    manager: WebSocketManager, thread_agents: list[tuple[str, str]], agent: tuple[str, str] = HR_BOT
) -> None:
    event, topic = ChunkEvent(content="hi", model_name="m"), _topic(agent)
    await manager.send_agent_event(event, topic, USER_ID)
    await manager.send_agent_event_to_scoped(event, topic, USER_ID, thread_agents)


def _topic(agent: tuple[str, str] = HR_BOT) -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class=agent[0],
        agent_id=agent[1],
        thread_id=THREAD_ID,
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

        await _send_to_all(manager, [HR_BOT])

        assert (len(scoped.sent), len(unscoped.sent)) == (1, 1)

    @pytest.mark.asyncio
    async def test_a_thread_holding_an_agent_outside_the_scope_skips_the_scoped_connection(self) -> None:
        """The event's own agent is in scope, but the thread also holds one that is not, so the token cannot read it."""
        manager = WebSocketManager()
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        await _send_to_all(manager, [HR_BOT, FINANCE_BOT])

        assert (len(scoped.sent), len(unscoped.sent)) == (0, 1)

    @pytest.mark.asyncio
    async def test_an_event_from_an_agent_outside_the_scope_skips_the_scoped_connection(self) -> None:
        """Its agent is not stored on the thread (a switched chat, a sub-agent, or the thread cache is stale)."""
        manager = WebSocketManager()
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        await _send_to_all(manager, [HR_BOT], FINANCE_BOT)

        assert (len(scoped.sent), len(unscoped.sent)) == (0, 1)

    @pytest.mark.asyncio
    async def test_a_members_own_message_reaches_the_scoped_connection_of_a_thread_in_scope(self) -> None:
        """It is published as the UserAgent, which names the member and no agent a scope could cover."""
        manager = WebSocketManager()
        scoped = await _connected(manager, HR_BOT_SCOPE)

        await _send_to_all(manager, [HR_BOT], MEMBER_MESSAGE)

        assert len(scoped.sent) == 1

    @pytest.mark.asyncio
    async def test_sending_without_the_thread_agents_leaves_out_the_scoped_connection(self) -> None:
        manager = WebSocketManager()
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        await manager.send_agent_event(ChunkEvent(content="hi", model_name="m"), _topic(), USER_ID)

        assert (len(scoped.sent), len(unscoped.sent)) == (0, 1)

    @pytest.mark.asyncio
    async def test_a_connection_closed_while_another_fails_does_not_break_the_send(self) -> None:
        manager = WebSocketManager()
        broken = await _connected(manager, None)

        async def close_and_fail(_: dict) -> None:
            await manager.disconnect(broken, USER_ID)
            raise RuntimeError("closed")

        broken.send_json = close_and_fail
        await manager.send_agent_event(ChunkEvent(content="hi", model_name="m"), _topic(), USER_ID)

        assert manager.active_connections == {}

    @pytest.mark.asyncio
    async def test_a_scope_reaching_every_agent_is_not_kept(self) -> None:
        """It filters nothing, and a kept scope would cost every event of the user's threads an event lookup."""
        manager = WebSocketManager()
        full_access = await _connected(manager, FULL_ACCESS_SCOPE)

        await manager.send_agent_event(ChunkEvent(content="hi", model_name="m"), _topic(), USER_ID)

        assert (manager.connection_token_scopes, manager.has_scoped_connection([USER_ID])) == ({}, False)
        assert len(full_access.sent) == 1

    @pytest.mark.asyncio
    async def test_a_narrow_scope_counts_as_a_scoped_connection_of_its_user_only(self) -> None:
        manager = WebSocketManager()
        await _connected(manager, HR_BOT_SCOPE)

        assert (manager.has_scoped_connection([USER_ID]), manager.has_scoped_connection(["user-2"])) == (True, False)

    @pytest.mark.asyncio
    async def test_a_disconnected_scope_is_forgotten(self) -> None:
        manager = WebSocketManager()
        scoped = await _connected(manager, HR_BOT_SCOPE)

        await manager.disconnect(scoped, USER_ID)

        assert manager.connection_token_scopes == {}


class TestSenderLooksUpSpeakers:
    """The sender hands the manager every agent stored on or speaking in the thread, as the thread reads check."""

    @pytest.fixture(autouse=True)
    def stored_thread(self) -> Iterator[None]:
        web_socket_sender._THREAD_CACHE.clear()
        web_socket_sender._SPEAKER_CACHE.clear()
        thread = SimpleNamespace(
            users=[SimpleNamespace(user_id=USER_ID)],
            agents=[SimpleNamespace(agent_class=HR_BOT[0], agent_id=HR_BOT[1])],
        )
        with patch.object(ThreadEntity, "get_thread_by_id", AsyncMock(return_value=thread)):
            yield
        web_socket_sender._THREAD_CACHE.clear()
        web_socket_sender._SPEAKER_CACHE.clear()

    @staticmethod
    def _speakers(*agents: tuple[str, str]):
        return patch.object(
            PersistedAgentEventEntity, "agents_by_thread", MagicMock(return_value={THREAD_ID: list(agents)})
        )

    @staticmethod
    async def _send(sender: WebSocketSender, agent: tuple[str, str] = HR_BOT) -> None:
        await sender.send_event(ChunkEvent(content="hi", model_name="m"), _topic(agent))

    @pytest.mark.asyncio
    async def test_a_thread_where_an_agent_outside_the_scope_spoke_skips_the_scoped_connection(self) -> None:
        """The agent was switched to mid-chat and never stored on the thread, but its answer is in it."""
        manager = WebSocketManager()
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        with self._speakers(HR_BOT, FINANCE_BOT):
            await self._send(_sender(manager))

        assert (len(scoped.sent), len(unscoped.sent)) == (0, 1)

    @pytest.mark.asyncio
    async def test_an_agent_that_starts_speaking_holds_back_the_later_events_of_the_thread(self) -> None:
        manager = WebSocketManager()
        scoped = await _connected(manager, HR_BOT_SCOPE)
        sender = _sender(manager)

        with self._speakers(HR_BOT) as agents_by_thread:
            await self._send(sender)
            await self._send(sender, FINANCE_BOT)
            await self._send(sender)

        assert (len(scoped.sent), agents_by_thread.call_count) == (1, 1)

    @pytest.mark.asyncio
    async def test_an_agent_that_spoke_while_no_scoped_connection_was_open_still_counts(self) -> None:
        """The speakers cached for an earlier scoped connection must not miss it when another one opens."""
        manager = WebSocketManager()
        sender = _sender(manager)
        earlier = await _connected(manager, HR_BOT_SCOPE)

        with self._speakers(HR_BOT) as agents_by_thread:
            await self._send(sender)
            await manager.disconnect(earlier, USER_ID)
            await self._send(sender, FINANCE_BOT)
            later = await _connected(manager, HR_BOT_SCOPE)
            await self._send(sender)

        assert (len(earlier.sent), len(later.sent), agents_by_thread.call_count) == (1, 0, 1)

    @pytest.mark.asyncio
    async def test_an_agent_whose_event_is_not_stored_yet_still_counts(self) -> None:
        """The lookup reads the stored events once and is cached, so an event still waiting would be missed."""
        manager = WebSocketManager()
        sender = _sender(manager)
        scoped = await _connected(manager, HR_BOT_SCOPE)
        stored = [HR_BOT]
        sender.event_persister.wait_until_stored.side_effect = lambda: stored.append(FINANCE_BOT)

        with patch.object(
            PersistedAgentEventEntity, "agents_by_thread", side_effect=lambda _: {THREAD_ID: list(stored)}
        ):
            await self._send(sender)
            await self._send(sender)

        assert (scoped.sent, sender.event_persister.wait_until_stored.await_count) == ([], 1)

    @pytest.mark.asyncio
    async def test_events_that_wait_for_the_lookup_stay_in_order_with_the_ones_after_it(self) -> None:
        manager = WebSocketManager()
        sender = _sender(manager)
        scoped = await _connected(manager, HR_BOT_SCOPE)
        waiting: list[asyncio.Future[None]] = []

        async def wait_until_stored() -> None:
            waiting.append(asyncio.get_running_loop().create_future())
            await waiting[-1]

        async def send(content: str) -> None:
            await sender.send_event(ChunkEvent(content=content, model_name="m"), _topic(HR_BOT))

        sender.event_persister.wait_until_stored.side_effect = wait_until_stored
        with self._speakers(HR_BOT):
            tasks = [asyncio.create_task(send(content)) for content in "abc"]
            await asyncio.sleep(0.05)
            waiting[0].set_result(None)
            await asyncio.sleep(0.05)
            tasks.append(asyncio.create_task(send("d")))
            await asyncio.sleep(0.05)
            for wait in waiting[1:]:
                wait.set_result(None)
            await asyncio.gather(*tasks)

        assert [sent["event"]["content"] for sent in scoped.sent] == ["a", "b", "c", "d"]

    @pytest.mark.asyncio
    async def test_an_unscoped_connection_does_not_wait_for_the_events_to_be_stored(self) -> None:
        manager = WebSocketManager()
        sender = _sender(manager)
        scoped, unscoped = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)
        stored = asyncio.Event()
        sender.event_persister.wait_until_stored.side_effect = stored.wait

        with self._speakers(HR_BOT):
            sending = asyncio.create_task(self._send(sender))
            await asyncio.sleep(0.05)
            sent_while_waiting = (len(scoped.sent), len(unscoped.sent))
            stored.set()
            await sending

        assert (sent_while_waiting, len(scoped.sent), len(unscoped.sent)) == ((0, 1), 1, 1)

    @pytest.mark.asyncio
    async def test_an_agent_whose_event_is_still_being_sent_already_counts(self) -> None:
        """A slow connection holds up one event; the next one overtakes it on its way to the scoped connection."""
        manager = WebSocketManager()
        sender = _sender(manager)
        scoped, slow = await _connected(manager, HR_BOT_SCOPE), await _connected(manager, None)

        with self._speakers(HR_BOT):
            await self._send(sender)
            slow_send, resume = slow.send_json, asyncio.Event()

            async def hold(data: dict) -> None:
                slow.send_json = slow_send
                await resume.wait()

            slow.send_json = hold
            overtaken = asyncio.create_task(self._send(sender, FINANCE_BOT))
            await asyncio.sleep(0.01)
            await self._send(sender)
            resume.set()
            await overtaken

        assert len(scoped.sent) == 1

    @pytest.mark.asyncio
    async def test_an_agent_that_speaks_during_the_lookup_still_counts(self) -> None:
        manager = WebSocketManager()
        sender = _sender(manager)
        speakers: list[tuple[str, str]] = [HR_BOT]
        web_socket_sender._SPEAKER_CACHE[THREAD_ID] = pending = asyncio.get_running_loop().create_future()

        WebSocketSender.note_speaker(_topic(FINANCE_BOT))
        pending.set_result(speakers)
        await asyncio.sleep(0)
        scoped = await _connected(manager, HR_BOT_SCOPE)
        await self._send(sender)

        assert (speakers, len(scoped.sent)) == ([HR_BOT, FINANCE_BOT], 0)

    @pytest.mark.asyncio
    async def test_a_members_message_does_not_hold_back_the_thread(self) -> None:
        manager = WebSocketManager()
        sender = _sender(manager)
        scoped = await _connected(manager, HR_BOT_SCOPE)

        with self._speakers(HR_BOT):
            await self._send(sender, MEMBER_MESSAGE)
            await self._send(sender)
            await manager.disconnect(scoped, USER_ID)
            await self._send(sender, MEMBER_MESSAGE)
            later = await _connected(manager, HR_BOT_SCOPE)
            await self._send(sender)

        assert (len(scoped.sent), len(later.sent)) == (2, 1)

    @pytest.mark.asyncio
    async def test_no_scoped_connection_looks_up_no_events(self) -> None:
        manager = WebSocketManager()
        full_access, unscoped = await _connected(manager, FULL_ACCESS_SCOPE), await _connected(manager, None)

        with self._speakers(HR_BOT, FINANCE_BOT) as agents_by_thread:
            await self._send(_sender(manager), FINANCE_BOT)

        assert (len(full_access.sent), len(unscoped.sent), agents_by_thread.called) == (1, 1, False)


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
