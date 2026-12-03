"""Tests for JSPoller: the optional `inactive_threshold` on consumer creation, which lets the
JetStream server reap a short-lived consumer even if its client is killed (SIGKILL/OOM), and the
fetch-error handling of `poll`, which must keep idle timeouts out of the error log."""

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from nats.errors import ConnectionClosedError
from nats.errors import TimeoutError as NatsTimeoutError
from nats.js.errors import FetchTimeoutError, NotFoundError

from swiss_ai_hub.core.polling.js_poller import JSPoller


@pytest.fixture
def mock_js() -> MagicMock:
    js = MagicMock()
    js.consumer_info = AsyncMock(side_effect=NotFoundError())
    js.add_consumer = AsyncMock()
    return js


@pytest.fixture
def poller(mock_js: MagicMock) -> JSPoller:
    return JSPoller(
        js=mock_js,
        stream_name="my-stream",
        stream_subject="my.subject",
        consumer_name="my-consumer",
    )


class TestEnsureConsumerExists:
    @pytest.mark.asyncio
    async def test_leaves_inactive_threshold_unset_by_default(self, poller: JSPoller, mock_js: MagicMock) -> None:
        """Long-lived durable consumers (the default use case) must keep their previous
        behavior: no inactive_threshold, so the server never auto-deletes them."""
        await poller.ensure_consumer_exists()

        mock_js.add_consumer.assert_called_once()
        _, kwargs = mock_js.add_consumer.call_args
        assert kwargs["config"].inactive_threshold is None

    @pytest.mark.asyncio
    async def test_passes_inactive_threshold_through_to_the_consumer_config(
        self, poller: JSPoller, mock_js: MagicMock
    ) -> None:
        await poller.ensure_consumer_exists(inactive_threshold=300.0)

        _, kwargs = mock_js.add_consumer.call_args
        config = kwargs["config"]
        assert config.durable_name == "my-consumer"
        assert config.inactive_threshold == 300.0

    @pytest.mark.asyncio
    async def test_does_not_recreate_an_already_existing_consumer(self, poller: JSPoller, mock_js: MagicMock) -> None:
        """Even when a caller asks for inactive_threshold, an already-existing consumer must be
        left alone -- ensure_consumer_exists only sets config on creation."""
        mock_js.consumer_info = AsyncMock(return_value=MagicMock())

        await poller.ensure_consumer_exists(inactive_threshold=300.0)

        mock_js.add_consumer.assert_not_called()


POLLER_LOGGER = "swiss_ai_hub.core.polling.js_poller"


@pytest.fixture
def subscription(mock_js: MagicMock) -> MagicMock:
    pull_subscription = MagicMock()
    pull_subscription.fetch = AsyncMock()
    mock_js.pull_subscribe = AsyncMock(return_value=pull_subscription)
    return pull_subscription


class TestPollFetchErrors:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "timeout",
        [asyncio.TimeoutError(), NatsTimeoutError(), FetchTimeoutError()],
        ids=["bare_asyncio_timeout", "nats_timeout", "fetch_timeout"],
    )
    async def test_idle_fetch_timeout_is_not_logged(
        self,
        poller: JSPoller,
        subscription: MagicMock,
        timeout: Exception,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """nats-py's `_fetch_n` raises a bare asyncio.TimeoutError, whose text is empty, when the
        deadline runs out before its lingering pull (aihub-incidents#100); it must be as quiet as
        the nats timeouts that print `nats: timeout`, at every level."""
        subscription.fetch.side_effect = timeout

        with caplog.at_level(logging.DEBUG, logger=POLLER_LOGGER):
            messages = [message async for message in poller.poll()]

        assert messages == []
        assert [record for record in caplog.records if record.name == POLLER_LOGGER] == []

    @pytest.mark.asyncio
    async def test_other_fetch_errors_are_logged_with_their_class(
        self, poller: JSPoller, subscription: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A real failure such as a lost NATS connection must stay visible, named even when its
        text would be empty."""
        subscription.fetch.side_effect = ConnectionClosedError()

        with caplog.at_level(logging.DEBUG, logger=POLLER_LOGGER):
            messages = [message async for message in poller.poll()]

        poller_records = [record for record in caplog.records if record.name == POLLER_LOGGER]
        assert messages == []
        assert [record.levelno for record in poller_records] == [logging.ERROR]
        assert "ConnectionClosedError" in poller_records[0].getMessage()


def message_with_sequence(sequence: int) -> MagicMock:
    message = MagicMock()
    message.metadata.sequence.stream = sequence
    return message


@pytest.fixture
def replayed_event(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    event = MagicMock()
    monkeypatch.setattr("swiss_ai_hub.core.polling.js_poller.BaseEvent.deserialize_event", lambda _data: event)
    return event


class TestReplay:
    @pytest.mark.asyncio
    async def test_a_timeout_with_events_pending_does_not_end_the_replay(
        self, poller: JSPoller, subscription: MagicMock, replayed_event: MagicMock
    ) -> None:
        """A server too slow to answer within the fetch timeout looks exactly like a drained
        stream; ending there would start the agent on a partial history without any error."""
        subscription.fetch.side_effect = [
            [message_with_sequence(1)],
            NatsTimeoutError(),
            [message_with_sequence(2)],
            NatsTimeoutError(),
        ]
        subscription.consumer_info = AsyncMock(side_effect=[MagicMock(num_pending=1), MagicMock(num_pending=0)])
        subscription.unsubscribe = AsyncMock()

        sequences = [message.sequence async for message in poller.replay()]

        assert sequences == [1, 2]

    @pytest.mark.asyncio
    async def test_reuses_one_subscription_and_unsubscribes_it(
        self, poller: JSPoller, mock_js: MagicMock, subscription: MagicMock, replayed_event: MagicMock
    ) -> None:
        subscription.fetch.side_effect = [[message_with_sequence(1)], [message_with_sequence(2)], []]
        subscription.consumer_info = AsyncMock(return_value=MagicMock(num_pending=0))
        subscription.unsubscribe = AsyncMock()

        [message async for message in poller.replay()]

        mock_js.pull_subscribe.assert_awaited_once()
        subscription.unsubscribe.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_other_fetch_errors_propagate_and_still_unsubscribe(
        self, poller: JSPoller, subscription: MagicMock
    ) -> None:
        subscription.fetch.side_effect = ConnectionClosedError()
        subscription.unsubscribe = AsyncMock()

        with pytest.raises(ConnectionClosedError):
            [message async for message in poller.replay()]

        subscription.unsubscribe.assert_awaited_once()
