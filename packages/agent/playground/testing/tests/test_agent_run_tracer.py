"""Tests for AgentRunTracer — OTEL + Langfuse span enrichment for agent runs."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bson import ObjectId
from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes
from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, SpanContext, StatusCode, TraceFlags
from pydantic import BaseModel
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.dispatcher import TraceStore
from swiss_ai_hub.core.events.agent import StartEvent
from swiss_ai_hub.core.secrets import SecretRedactor
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.tracing.agent_run_tracer import AgentRunTracer

_FAKE_TRACEPARENT = {"traceparent": "00-0000000000000000000000000000dead-000000000000beef-01"}


class _DatedItem(BaseModel):
    """Stand-in for a nested payload holding a datetime, e.g. UnreadMailSummary with its Date header."""

    date: datetime | None = None


class _DatedEvent(StartEvent):
    items: list[_DatedItem] = []


@pytest.fixture
def mock_redis() -> AsyncMock:
    """Mock Redis client that stores data in a local dict."""
    redis_data: dict[str, bytes] = {}

    mock = AsyncMock()

    async def mock_get(key: str):
        return redis_data.get(key)

    async def mock_set(key: str, value: str, ex: int | None = None):
        redis_data[key] = value.encode() if isinstance(value, str) else value

    async def mock_delete(key: str):
        redis_data.pop(key, None)

    async def mock_scan(match: str = "*", count: int = 100):
        matching = [k.encode() for k in redis_data if k.startswith(match.replace("*", ""))]
        return (0, matching)

    mock.get = AsyncMock(side_effect=mock_get)
    mock.set = AsyncMock(side_effect=mock_set)
    mock.delete = AsyncMock(side_effect=mock_delete)
    mock.scan = AsyncMock(side_effect=mock_scan)
    return mock


@pytest.fixture
def trace_store(mock_redis: AsyncMock) -> TraceStore:
    return TraceStore(mock_redis)


@pytest.fixture
def tracer(trace_store: TraceStore) -> AgentRunTracer:
    return AgentRunTracer(trace_store)


@pytest.fixture
def topic() -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class="TestAgent",
        agent_id="test-1",
        thread_id=str(ObjectId()),
        run_id=str(ObjectId()),
        display_id=str(ObjectId()),
        event_id=str(ObjectId()),
        event_type="control_event",
        event_name="StartEvent",
    )


class TestTraceRunStart:
    """Tests for trace_run_start — stores per-run metadata in Redis."""

    @pytest.mark.asyncio
    async def test_stores_user_query_for_user_message(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = True
        event.user_query = "Hello world"
        event.user = MagicMock()
        event.user.id = "user-42"

        await tracer.trace_run_start(topic, event)

        eci = topic.execution_context_id
        assert await trace_store.get_user_input(eci) == "Hello world"
        assert await trace_store.get_user_id(eci) == "user-42"

    @pytest.mark.asyncio
    async def test_stores_empty_for_non_user_message(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = False

        await tracer.trace_run_start(topic, event)

        eci = topic.execution_context_id
        assert await trace_store.get_user_input(eci) == ""
        assert await trace_store.get_user_id(eci) == ""

    @pytest.mark.asyncio
    async def test_stores_trace_context_carrier(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = False

        await tracer.trace_run_start(topic, event)

        carrier = await trace_store.get_run_context_carrier(topic.execution_context_id)
        assert carrier is not None
        assert isinstance(carrier, dict)


class TestTraceStepStart:
    """Tests for trace_step_start — creates OTEL spans with context propagation."""

    @pytest.mark.asyncio
    async def test_creates_span_with_attributes(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        mock_span = MagicMock()
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        tracer.tracer = mock_tracer

        async def dummy_step():
            pass

        with (
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.set_span_in_context"),
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.context") as mock_ctx,
        ):
            mock_ctx.attach.return_value = "token"

            async with tracer.trace_step_start(topic, dummy_step, {"arg": "val"}, SecretRedactor.none()) as span:
                assert span is mock_span

        mock_tracer.start_span.assert_called_once()
        mock_span.end.assert_called_once()

    @pytest.mark.asyncio
    async def test_detaches_context_on_exception(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        mock_span = MagicMock()
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        tracer.tracer = mock_tracer

        async def dummy_step():
            pass

        with (
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.set_span_in_context"),
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.context") as mock_ctx,
        ):
            mock_ctx.attach.return_value = "token"

            with pytest.raises(ValueError):
                async with tracer.trace_step_start(topic, dummy_step, {}, SecretRedactor.none()) as _:
                    raise ValueError("step failed")

            mock_ctx.detach.assert_called_once_with("token")
            mock_span.end.assert_called_once()

    @pytest.mark.asyncio
    async def test_serializes_event_carrying_nested_datetime(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic
    ) -> None:
        """A step input holding a datetime must not break span creation — real mail servers always set Date,
        so the IMAP agent died here while GreenMail fixtures (no parseable Date) kept it hidden."""
        mock_span = MagicMock()
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        tracer.tracer = mock_tracer

        async def dummy_step():
            pass

        event = _DatedEvent(items=[_DatedItem(date=datetime(2022, 11, 28, 11, 51, 27, tzinfo=UTC))])

        with (
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.set_span_in_context"),
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.context") as mock_ctx,
        ):
            mock_ctx.attach.return_value = "token"

            async with tracer.trace_step_start(topic, dummy_step, {"event": event}, SecretRedactor.none()) as span:
                assert span is mock_span

        attributes = mock_tracer.start_span.call_args.kwargs["attributes"]
        assert "2022-11-28 11:51:27" in attributes[SpanAttributes.INPUT_VALUE]


class TestTraceStepStop:
    """Tests for trace_step_stop — sets Langfuse trace-level span attributes."""

    @pytest.mark.asyncio
    async def test_sets_langfuse_trace_attributes(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        # Store metadata via trace_run_start so Redis has the data
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = True
        event.user_query = "user question"
        event.user = MagicMock()
        event.user.id = "user-42"

        await tracer.trace_run_start(topic, event)

        mock_span = MagicMock()

        await tracer.trace_step_stop(mock_span, None, topic, SecretRedactor.none())

        mock_span.set_attributes.assert_called_once()
        attrs = mock_span.set_attributes.call_args[0][0]

        assert attrs["langfuse.trace.name"] == f"🤖 {topic.agent_class}/{topic.agent_id}"
        assert attrs["langfuse.trace.input"] == "user question"
        assert attrs["langfuse.user.id"] == "user-42"
        assert attrs["langfuse.session.id"] == topic.thread_id
        mock_span.set_status.assert_not_called()

    @pytest.mark.asyncio
    async def test_sets_output_on_final_step(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        # Store empty input/user via trace_run_start
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = False
        await tracer.trace_run_start(topic, event)

        # Simulate a semantic event that caches output
        semantic_event = MagicMock()
        semantic_event.is_stop_event = False
        semantic_event.is_semantic_event = True
        semantic_event.to_trace_dict.return_value = {"type": "llm"}
        semantic_event.to_semantic_convention.return_value = {}
        semantic_event.output_messages = [MagicMock(content="final answer")]
        semantic_event.token_count_prompt = None
        semantic_event.token_count_completion = None
        semantic_event.token_count_total = None

        mock_span = MagicMock()
        await tracer.trace_step_stop(mock_span, [semantic_event], topic, SecretRedactor.none())

        # Now test the final step reads the cached output
        stop_event = MagicMock()
        stop_event.is_stop_event = True
        stop_event.is_semantic_event = False
        stop_event.to_trace_dict.return_value = {"type": "stop"}

        mock_span2 = MagicMock()
        await tracer.trace_step_stop(mock_span2, [stop_event], topic, SecretRedactor.none())

        attrs = mock_span2.set_attributes.call_args_list[-1][0][0]
        assert attrs["langfuse.trace.output"] == "final answer"


class TestTokenScopeOnTheTrace:
    """A run started with a scoped API token shows the scope on its trace, as metadata and a filterable tag (#2653)."""

    SCOPE = ["aihub.user.service.agent", "aihub.user.agent.TestAgent.test-1"]

    @staticmethod
    async def _trace_attributes(tracer: AgentRunTracer, topic: AgentInstanceTopic, token_scope: list[str] | None):
        user = UserIdentity(id="user-42", name="Alice", email="alice@example.com", roles=[], token_scope=token_scope)
        await tracer.trace_run_start(topic, StartEvent(user=user))
        span = MagicMock()

        await tracer.trace_step_stop(span, None, topic, SecretRedactor.none())

        return span.set_attributes.call_args[0][0]

    @pytest.mark.asyncio
    async def test_a_scoped_run_shows_its_scope(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        attrs = await self._trace_attributes(tracer, topic, self.SCOPE)

        assert attrs["langfuse.trace.metadata.token_scope"] == self.SCOPE
        assert AgentRunTracer.TOKEN_SCOPED_TAG in attrs["langfuse.trace.tags"]

    @pytest.mark.asyncio
    async def test_an_unscoped_run_shows_none(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        attrs = await self._trace_attributes(tracer, topic, None)

        assert "langfuse.trace.metadata.token_scope" not in attrs
        assert attrs["langfuse.trace.tags"] == [topic.agent_class, topic.agent_id]


class TestTraceStepError:
    """Tests for trace_step_error — marks span as errored."""

    def test_sets_error_status(self, tracer: AgentRunTracer) -> None:
        mock_span = MagicMock()
        error = RuntimeError("something broke")

        tracer.trace_step_error(mock_span, error, SecretRedactor.none())

        mock_span.set_status.assert_called_once_with(StatusCode.ERROR, "something broke")


class TestTraceStepOk:
    """Tests for trace_step_ok — marks span as succeeded once the step's results are published."""

    def test_sets_ok_status(self, tracer: AgentRunTracer) -> None:
        mock_span = MagicMock()

        tracer.trace_step_ok(mock_span)

        mock_span.set_status.assert_called_once_with(StatusCode.OK)


class TestAitlWrapperSpan:
    """Tests for start_aitl_wrapper_span / close_aitl_wrapper_span — AITL bridge spans."""

    @pytest.fixture
    def caller_topic(self) -> AgentInstanceTopic:
        return AgentInstanceTopic(
            agent_class="OrchestratorAgent",
            agent_id="orch-1",
            thread_id=str(ObjectId()),
            run_id=str(ObjectId()),
            display_id=str(ObjectId()),
            event_id=str(ObjectId()),
            event_type="control_event",
            event_name="StartEvent",
        )

    @pytest.mark.asyncio
    async def test_creates_span_with_agent_kind(self, tracer: AgentRunTracer, caller_topic: AgentInstanceTopic) -> None:
        mock_span = MagicMock()
        mock_span.get_span_context.return_value = MagicMock(trace_id=1, span_id=2)
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        tracer.tracer = mock_tracer

        start_event = StartEvent()
        span = await tracer.start_aitl_wrapper_span(
            caller_topic=caller_topic,
            target_agent_class="WorkerAgent",
            target_agent_id="worker-1",
            target_run_id=str(ObjectId()),
            target_thread_id=caller_topic.thread_id,
            start_event=start_event,
        )

        assert span is mock_span
        call_kwargs = mock_tracer.start_span.call_args
        attrs = call_kwargs.kwargs["attributes"]
        assert attrs[SpanAttributes.OPENINFERENCE_SPAN_KIND] == OpenInferenceSpanKindValues.AGENT.value
        assert attrs[SpanAttributes.INPUT_VALUE] == ""
        assert "AITL -> WorkerAgent/worker-1" == call_kwargs.kwargs["name"]

    @pytest.mark.asyncio
    async def test_stores_trace_context_in_redis(
        self, tracer: AgentRunTracer, caller_topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        real_span_context = SpanContext(
            trace_id=0xABCD, span_id=0x1234, is_remote=False, trace_flags=TraceFlags(TraceFlags.SAMPLED)
        )
        real_span = NonRecordingSpan(real_span_context)
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = real_span
        tracer.tracer = mock_tracer

        target_run_id = str(ObjectId())
        target_thread_id = caller_topic.thread_id

        await tracer.start_aitl_wrapper_span(
            caller_topic=caller_topic,
            target_agent_class="WorkerAgent",
            target_agent_id="worker-1",
            target_run_id=target_run_id,
            target_thread_id=target_thread_id,
            start_event=StartEvent(),
        )

        carrier = await trace_store.get_aitl_parent_context(target_run_id)
        assert carrier is not None
        assert "traceparent" in carrier
        assert await trace_store.get_aitl_target_agent_class(target_run_id) == "WorkerAgent"

    def test_close_claims_no_outcome_it_cannot_know(self) -> None:
        """The delegated run answers through JetStream later; its own spans carry how it ended."""
        mock_span = MagicMock()

        AgentRunTracer.close_aitl_wrapper_span(mock_span)

        mock_span.end.assert_called_once()
        mock_span.set_status.assert_not_called()
        mock_span.set_attribute.assert_not_called()


class TestAitlParentContext:
    """Tests for _get_aitl_parent_context — reconstructs parent span for AITL delegation."""

    @pytest.mark.asyncio
    async def test_returns_none_when_no_aitl_keys(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        result = await tracer._get_aitl_parent_context(topic)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_context_when_aitl_keys_exist(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        eci = topic.execution_context_id
        await trace_store.store_aitl_parent_context(eci, _FAKE_TRACEPARENT, topic.agent_class)

        result = await tracer._get_aitl_parent_context(topic)

        assert result is not None

    @pytest.mark.asyncio
    async def test_returns_none_when_agent_class_mismatch(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        """Handles share_run_id=True where both agents share a TraceStore namespace."""
        eci = topic.execution_context_id
        await trace_store.store_aitl_parent_context(eci, _FAKE_TRACEPARENT, "DifferentAgent")

        result = await tracer._get_aitl_parent_context(topic)
        assert result is None


class TestTraceStepStartAitl:
    """Tests for trace_step_start with AITL parent context."""

    @pytest.mark.asyncio
    async def test_uses_aitl_parent_context_when_available(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        eci = topic.execution_context_id
        await trace_store.store_aitl_parent_context(eci, _FAKE_TRACEPARENT, topic.agent_class)

        mock_span = MagicMock()
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        tracer.tracer = mock_tracer

        async def dummy_step():
            pass

        with (
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.set_span_in_context"),
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.context") as mock_ctx,
        ):
            mock_ctx.attach.return_value = "token"

            async with tracer.trace_step_start(topic, dummy_step, {}, SecretRedactor.none()) as span:
                assert span is mock_span

        call_kwargs = mock_tracer.start_span.call_args
        assert call_kwargs.kwargs.get("context") is not None


class TestTraceStepStopAitl:
    """Tests for trace_step_stop with AITL delegation."""

    @pytest.mark.asyncio
    async def test_suppresses_langfuse_trace_attrs_for_aitl_delegated(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = False
        await tracer.trace_run_start(topic, event)

        eci = topic.execution_context_id
        await trace_store.store_aitl_parent_context(eci, _FAKE_TRACEPARENT, topic.agent_class)

        mock_span = MagicMock()
        await tracer.trace_step_stop(mock_span, None, topic, SecretRedactor.none())

        attrs = mock_span.set_attributes.call_args[0][0]
        assert "langfuse.trace.name" not in attrs
        assert "langfuse.trace.input" not in attrs
        assert "langfuse.trace.output" not in attrs
        assert "langfuse.user.id" not in attrs

    @pytest.mark.asyncio
    async def test_does_not_suppress_for_caller_with_shared_run_id(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        """share_run_id=True: caller sees AITL keys but agent_class doesn't match, so trace attrs are NOT suppressed."""
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = True
        event.user_query = "test"
        event.user = MagicMock()
        event.user.id = "user-1"
        await tracer.trace_run_start(topic, event)

        eci = topic.execution_context_id
        await trace_store.store_aitl_parent_context(eci, _FAKE_TRACEPARENT, "DifferentAgent")

        mock_span = MagicMock()
        await tracer.trace_step_stop(mock_span, None, topic, SecretRedactor.none())

        attrs = mock_span.set_attributes.call_args[0][0]
        assert "langfuse.trace.name" in attrs
        assert "langfuse.trace.input" in attrs
        assert "langfuse.user.id" in attrs

    @pytest.mark.asyncio
    async def test_still_sets_session_id_for_aitl_delegated(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        event = MagicMock(spec=StartEvent)
        event.is_user_message_event = False
        await tracer.trace_run_start(topic, event)

        eci = topic.execution_context_id
        await trace_store.store_aitl_parent_context(eci, _FAKE_TRACEPARENT, topic.agent_class)

        mock_span = MagicMock()
        await tracer.trace_step_stop(mock_span, None, topic, SecretRedactor.none())

        attrs = mock_span.set_attributes.call_args[0][0]
        assert attrs["langfuse.session.id"] == topic.thread_id
        assert attrs["deployment.environment.name"] == "agent"


class TestGetStepParentContext:
    """Tests for _get_step_parent_context — resolves parent context with AITL > run-start > None priority."""

    @pytest.mark.asyncio
    async def test_returns_none_when_no_context_stored(self, tracer: AgentRunTracer, topic: AgentInstanceTopic) -> None:
        result = await tracer._get_step_parent_context(topic)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_run_context_when_no_aitl_keys(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        await trace_store.store_run_context_carrier(topic.execution_context_id, _FAKE_TRACEPARENT)

        result = await tracer._get_step_parent_context(topic)

        assert result is not None

    @pytest.mark.asyncio
    async def test_aitl_takes_precedence_over_run_context(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        """When both AITL and run-start contexts exist, AITL wins."""
        eci = topic.execution_context_id

        aitl_carrier = {"traceparent": "00-00000000000000000000000000aaaa00-000000000000aa00-01"}
        run_carrier = {"traceparent": "00-00000000000000000000000000bbbb00-000000000000bb00-01"}

        await trace_store.store_aitl_parent_context(eci, aitl_carrier, topic.agent_class)
        await trace_store.store_run_context_carrier(eci, run_carrier)

        result = await tracer._get_step_parent_context(topic)

        assert result is not None
        span = trace.get_current_span(result)
        span_ctx = span.get_span_context()
        assert span_ctx.trace_id == 0xAAAA00
        assert span_ctx.span_id == 0xAA00

    @pytest.mark.asyncio
    async def test_falls_through_to_run_context_when_aitl_class_mismatch(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        """share_run_id=True: AITL keys exist but target a different agent class."""
        eci = topic.execution_context_id

        aitl_carrier = {"traceparent": "00-00000000000000000000000000aaaa00-000000000000aa00-01"}
        run_carrier = {"traceparent": "00-00000000000000000000000000bbbb00-000000000000bb00-01"}

        await trace_store.store_aitl_parent_context(eci, aitl_carrier, "DifferentAgent")
        await trace_store.store_run_context_carrier(eci, run_carrier)

        result = await tracer._get_step_parent_context(topic)

        assert result is not None
        span = trace.get_current_span(result)
        span_ctx = span.get_span_context()
        assert span_ctx.trace_id == 0xBBBB00
        assert span_ctx.span_id == 0xBB00


class TestTraceStepStartRunContext:
    """Tests for trace_step_start using saved run context as parent."""

    @pytest.mark.asyncio
    async def test_uses_run_context_as_parent_when_available(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic, trace_store: TraceStore
    ) -> None:
        await trace_store.store_run_context_carrier(topic.execution_context_id, _FAKE_TRACEPARENT)

        mock_span = MagicMock()
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        tracer.tracer = mock_tracer

        async def dummy_step():
            pass

        with (
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.set_span_in_context"),
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.context") as mock_ctx,
        ):
            mock_ctx.attach.return_value = "token"

            async with tracer.trace_step_start(topic, dummy_step, {}, SecretRedactor.none()) as span:
                assert span is mock_span

        call_kwargs = mock_tracer.start_span.call_args
        assert call_kwargs.kwargs.get("context") is not None

    @pytest.mark.asyncio
    async def test_uses_none_context_when_no_run_context(
        self, tracer: AgentRunTracer, topic: AgentInstanceTopic
    ) -> None:
        mock_span = MagicMock()
        mock_tracer = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        tracer.tracer = mock_tracer

        async def dummy_step():
            pass

        with (
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.set_span_in_context"),
            patch("swiss_ai_hub.agent.tracing.agent_run_tracer.context") as mock_ctx,
        ):
            mock_ctx.attach.return_value = "token"

            async with tracer.trace_step_start(topic, dummy_step, {}, SecretRedactor.none()) as span:
                assert span is mock_span

        call_kwargs = mock_tracer.start_span.call_args
        assert call_kwargs.kwargs.get("context") is None
