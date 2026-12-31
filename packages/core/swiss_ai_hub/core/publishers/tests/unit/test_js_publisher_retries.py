"""A publish the broker refuses for its size fails at once; a timeout is still retried.

Retrying an oversized event resent the same bytes ten times a second apart, and each attempt left a pending JetStream
future behind, before the caller could end the run."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from nats.errors import MaxPayloadError
from nats.js.errors import BadRequestError

from swiss_ai_hub.core.events.base_event import BaseEvent
from swiss_ai_hub.core.publishers.js_publisher import JSPublisher

SUBJECT = "agent.MyAgent.profile.thread.display.run.controlEvent.BaseEvent.eid"


def _publisher(publish_async: AsyncMock) -> JSPublisher:
    js = MagicMock()
    js.publish_async = publish_async
    publisher = JSPublisher(name="test", js=js)
    publisher._ensured_streams.add("anything")
    return publisher


def _timing_out_once() -> AsyncMock:
    attempts: list[int] = []

    async def publish_async(*_args, **_kwargs) -> asyncio.Future:
        attempts.append(1)
        if len(attempts) == 1:
            raise TimeoutError
        ack = asyncio.Future()
        ack.set_result(MagicMock(seq=1, stream="test-stream"))
        return ack

    return AsyncMock(side_effect=publish_async)


@pytest.mark.asyncio
async def test_an_event_above_the_payload_limit_fails_without_retrying():
    publish_async = AsyncMock(side_effect=MaxPayloadError)
    publisher, event = _publisher(publish_async), BaseEvent()

    with patch("swiss_ai_hub.core.publishers.js_publisher.asyncio.sleep", new=AsyncMock()) as sleep:
        with pytest.raises(MaxPayloadError):
            await publisher.publish_event(event, SUBJECT)

    assert publish_async.await_count == 1
    sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_timeout_is_still_retried():
    publish_async = _timing_out_once()

    with patch("swiss_ai_hub.core.publishers.js_publisher.asyncio.sleep", new=AsyncMock()):
        await _publisher(publish_async).publish_event(BaseEvent(), SUBJECT)

    assert publish_async.await_count == 2


@pytest.mark.asyncio
async def test_a_stream_refusing_message_ttls_gets_the_event_without_one_at_once():
    """An agent built on an older SDK made its stream without message TTLs; a delegated start must still reach it."""
    sent_headers: list[dict[str, str]] = []

    async def publish_async(_subject, _payload, headers) -> asyncio.Future:
        sent_headers.append(dict(headers))
        if "Nats-TTL" in headers:
            raise BadRequestError(code=400, err_code=10166, description="per-message TTL is disabled")
        ack = asyncio.Future()
        ack.set_result(MagicMock(seq=1, stream="test-stream"))
        return ack

    with patch("swiss_ai_hub.core.publishers.js_publisher.asyncio.sleep", new=AsyncMock()) as sleep:
        await _publisher(AsyncMock(side_effect=publish_async)).publish_event(BaseEvent(), SUBJECT, ttl_seconds=30)

    assert [headers.get("Nats-TTL") for headers in sent_headers] == ["30s", None]
    sleep.assert_not_awaited()
