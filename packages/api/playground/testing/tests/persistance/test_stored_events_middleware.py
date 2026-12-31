"""A client sees an event before it is stored, so its next request must not read the events without it."""

import asyncio
import threading
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import FastAPI
from starlette.applications import Starlette
from starlette.routing import Mount
from swiss_ai_hub.core.events.agent import ThoughtEvent
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.api.persistance.events.event_persister import EventPersister
from swiss_ai_hub.api.persistance.events.stored_events_middleware import StoredEventsMiddleware
from swiss_ai_hub.api.runners.api_runner import ApiRunner

BURST = 10


def _mounted(api: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=Starlette(routes=[Mount("/api/v1", app=api)]))
    return httpx.AsyncClient(transport=transport, base_url="http://api/api/v1")


def _api(stored: list[str]) -> FastAPI:
    api = FastAPI()
    api.add_middleware(StoredEventsMiddleware, exempt_routes=("/health",))
    for path in ("/health", "/health/ready", "/threads", "/agents/health", "/healthy"):
        api.add_api_route(path, lambda: len(stored))
    return api


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "waits"),
    [("/threads", True), ("/agents/health", True), ("/healthy", True), ("/health", False), ("/health/ready", False)],
)
async def test_a_request_waits_for_the_events_before_it_but_a_health_probe_does_not(path: str, waits: bool):
    stored: list[str] = []
    database_is_back = threading.Event()
    api = _api(stored)
    api.state.event_persister = persister = EventPersister()
    topic = AgentInstanceTopic(
        agent_class="A",
        agent_id="a",
        thread_id="t",
        display_id="d",
        run_id="r",
        event_type="display_event",
        event_name="ThoughtEvent",
        event_id="e",
    )

    def store(event: ThoughtEvent, _: AgentInstanceTopic) -> None:
        database_is_back.wait(10)
        stored.append(event.reasoning_content)

    with patch.object(PersistedAgentEventEntity, "persist_event", store):
        writes = [
            asyncio.create_task(persister.persist_agent_event(ThoughtEvent(reasoning_content=str(number)), topic))
            for number in range(BURST)
        ]
        await asyncio.sleep(0)
        async with _mounted(api) as client:
            request = asyncio.create_task(client.get(path))
            await asyncio.wait([request], timeout=0.1 if waits else 5)
            answered_before_storing = request.done()
            database_is_back.set()
            seen = (await request).json()
        await asyncio.gather(*writes)

    assert (answered_before_storing, seen) == ((False, BURST) if waits else (True, 0))


@pytest.mark.asyncio
async def test_the_api_itself_waits_before_serving_a_request():
    api = ApiRunner()._get_api_app()
    api.add_api_route("/threads", lambda: "served")
    api.state.event_persister = persister = AsyncMock(spec=EventPersister)

    async with _mounted(api) as client:
        response = await client.get("/threads")

    assert response.json() == "served"
    persister.wait_until_stored.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_database_that_stores_nothing_does_not_hold_a_request_back_for_good(caplog: pytest.LogCaptureFixture):
    api = _api([])
    api.state.event_persister = persister = AsyncMock(spec=EventPersister)
    persister.wait_until_stored.side_effect = asyncio.Event().wait

    with patch.object(StoredEventsMiddleware, "MAX_WAIT_SECONDS", 0.01):
        async with _mounted(api) as client:
            response = await asyncio.wait_for(client.get("/threads"), timeout=5)

    assert response.status_code == 200
    assert "may miss the latest events" in caplog.text
