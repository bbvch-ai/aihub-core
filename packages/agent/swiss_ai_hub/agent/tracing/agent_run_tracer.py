import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any

from openinference.semconv.trace import OpenInferenceMimeTypeValues, OpenInferenceSpanKindValues, SpanAttributes
from opentelemetry import context, propagate, trace
from opentelemetry.trace import Span, StatusCode, set_span_in_context
from pydantic import BaseModel
from swiss_ai_hub.core.context import BaseContext
from swiss_ai_hub.core.dispatcher import TraceStore
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events import BaseEvent
from swiss_ai_hub.core.events.agent import StartEvent
from swiss_ai_hub.core.infrastructure import get_tracer
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.openinference_context import (
    openinference_trace_context,
)
from swiss_ai_hub.core.secrets import SecretRedactor
from swiss_ai_hub.core.topics import AgentInstanceTopic
from swiss_ai_hub.core.workflow import ListOfSize

logger = logging.getLogger(__name__)


class AgentRunTracer:
    """
    Coordinates the tracing of runs and steps using OpenTelemetry and Langfuse.

    Each workflow step gets its own span with Langfuse trace-level attributes
    (name, session, user, input/output) set via span attributes. Langfuse
    groups these spans into traces automatically.

    Run metadata (user input, user ID, LLM output) is stored in a dedicated
    TraceStore for cross-runner access in distributed environments. Cleanup
    is handled by TraceStore.delete_all() in the dispatcher on run completion.

    The ``langfuse.*`` span attributes used throughout this class are the
    documented way to enrich standard OTEL spans for Langfuse's OTEL ingestion
    endpoint (see https://langfuse.com/docs/integrations/opentelemetry).
    Regular OTEL tracing still works alongside them — any consumer that does
    not understand these attributes simply ignores them.
    """

    TOKEN_SCOPED_TAG = "token-scoped"

    def __init__(self, trace_store: TraceStore):
        self.trace_store = trace_store
        self.tracer = get_tracer(__name__)

    async def trace_run_start(self, topic: AgentInstanceTopic, event: StartEvent):
        """Stores the user input, user ID, and current trace context for the run.

        The trace context captured here anchors all step spans to the same
        Langfuse trace, even when the workflow is interrupted by HITL/BITL
        interactions that would otherwise introduce a new trace.
        """
        # Attribute the trace to the user and query whenever the start event carries them — not only chat
        # (UserMessageEvent) starts, but also programmatic starts (RAGStartEvent) and delegated system runs
        # (StoreUserMemoryRequestedEvent). Without this a delegated writer run has no user_id and an empty
        # input, so Langfuse falls back to rendering the raw messages array (looking like a chat trace).
        user = getattr(event, "user", None)
        user_id = user.id if user is not None else ""
        # Tenant is only reachable here: Langfuse gets it as trace metadata because LiteLLM cannot
        # carry it (custom request tags are enterprise-gated and silently dropped) — see #1451.
        tenant_id = user.acting_within_tenant.id if user is not None and user.acting_within_tenant else ""
        user_input = event.user_query if hasattr(event, "user_query") else ""
        logger.debug(f"Storing run metadata for {topic.run_id}")

        carrier: dict[str, str] = {}
        propagate.inject(carrier)

        eci = topic.execution_context_id
        await self.trace_store.store_run_context_carrier(eci, carrier)
        await self.trace_store.store_user_input(eci, user_input)
        await self.trace_store.store_user_id(eci, user_id)
        await self.trace_store.store_tenant_id(eci, tenant_id)
        await self.trace_store.store_token_scope(eci, user.token_scope if user is not None else None)

    @asynccontextmanager
    async def trace_step_start(
        self,
        topic: AgentInstanceTopic,
        step_method: Callable,
        kwargs: dict[str, Any],
        redactor: Annotated[SecretRedactor, "The run's decrypted config secrets, kept out of the span"],
    ) -> AsyncIterator[Span]:
        """
        Starts a step-level span for detailed observability.

        Uses explicit context attachment to ensure span context is properly
        propagated through async operations. This is required because using
        a sync 'with' block inside an async context manager can lose context
        across await boundaries. See: https://github.com/open-telemetry/opentelemetry-python/discussions/3792

        Step arguments include the decrypted config and its connection groups, so the inputs are redacted before
        they are serialised: Langfuse would otherwise store the IMAP, MCP and Jira credentials in plaintext.
        """
        logger.debug(f"Tracing step start for {topic.agent_class}.{step_method.__name__}")

        # Serialize inputs for observability
        input_values = {}
        for name, arg in kwargs.items():
            if isinstance(arg, BaseEvent):
                input_values[name] = arg.to_trace_dict()
            elif isinstance(arg, BaseContext):
                input_values[name] = await arg.to_serializable()
            elif isinstance(arg, ListOfSize):
                input_values[name] = [ev.model_dump() for ev in arg]
            elif isinstance(arg, EventDisplayer):
                pass  # EventDisplayer args are intentionally excluded from tracing
            elif isinstance(arg, BaseModel):
                input_values[name] = arg.model_dump()
            else:
                try:
                    json.dumps(arg)
                    input_values[name] = arg
                except TypeError:
                    input_values[name] = str(arg)

        span_name = f"{topic.agent_class}.{step_method.__name__}"
        attributes = {
            SpanAttributes.OPENINFERENCE_SPAN_KIND: OpenInferenceSpanKindValues.CHAIN.value,
            SpanAttributes.SESSION_ID: topic.thread_id,
            # default=str mirrors the output path below: step inputs carry types Python-mode model_dump leaves
            # as objects (nested datetimes, most commonly a mail Date header), which plain json.dumps refuses.
            SpanAttributes.INPUT_VALUE: self._serialised(input_values, redactor),
            SpanAttributes.INPUT_MIME_TYPE: OpenInferenceMimeTypeValues.JSON.value,
            SpanAttributes.TAG_TAGS: [topic.thread_id, topic.display_id, topic.run_id],
        }

        parent_context = await self._get_step_parent_context(topic)

        span = self.tracer.start_span(
            name=span_name,
            context=parent_context,
            kind=trace.SpanKind.CONSUMER,
            attributes=attributes,
        )

        # Create a new context with this span as the current span
        # and explicitly attach it so it persists across async boundaries
        ctx = set_span_in_context(span)
        token = context.attach(ctx)

        with openinference_trace_context():
            try:
                yield span
            finally:
                # Always detach the context and end the span
                context.detach(token)
                span.end()
                logger.debug(f"Finished tracing step: {span_name}")

    @staticmethod
    def _serialised(values: Any, redactor: SecretRedactor) -> str:
        """Redacts after `default=str` has run, since an object rendered with `str` can quote a secret too."""
        serialised = json.dumps(values, default=str)
        if redactor.is_empty:
            return serialised
        return json.dumps(redactor.redact(json.loads(serialised)))

    async def trace_step_stop(
        self,
        span: Span,
        output_events: list[BaseEvent] | None,
        topic: AgentInstanceTopic,
        redactor: Annotated[SecretRedactor, "The run's decrypted config secrets, kept out of the span"],
    ):
        """
        Records the step's output and sets Langfuse trace-level display. The status follows once the results are
        published (`trace_step_ok` / `trace_step_error`).
        """
        eci = topic.execution_context_id

        is_final_step = False
        if output_events:
            is_final_step = any(ev.is_stop_event for ev in output_events)
            span.set_attributes(
                {
                    SpanAttributes.OUTPUT_VALUE: self._serialised(
                        [ev.to_trace_dict() for ev in output_events], redactor
                    ),
                    SpanAttributes.OUTPUT_MIME_TYPE: OpenInferenceMimeTypeValues.JSON.value,
                }
            )
            semantic_event = next((ev for ev in output_events if ev.is_semantic_event), None)
            if semantic_event:
                await self._set_semantic_attributes(span, semantic_event, topic)

        # AITL-delegated agents must not overwrite the caller's trace-level display.
        is_aitl_delegated = await self._get_aitl_parent_context(topic) is not None

        if is_aitl_delegated:
            trace_attrs: dict[str, Any] = {
                "langfuse.session.id": topic.thread_id,
                "deployment.environment.name": "agent",
            }
        else:
            trace_attrs = self._root_trace_attributes(
                topic,
                user_input=await self.trace_store.get_user_input(eci),
                user_id=await self.trace_store.get_user_id(eci),
                tenant_id=await self.trace_store.get_tenant_id(eci),
                token_scope=await self.trace_store.get_token_scope(eci),
            )
            if is_final_step:
                trace_attrs["langfuse.trace.output"] = await self.trace_store.get_output(eci)
        span.set_attributes(trace_attrs)

    @classmethod
    def _root_trace_attributes(
        cls,
        topic: Annotated[AgentInstanceTopic, "The run that owns the trace"],
        user_input: Annotated[str, "The input that started the run"],
        user_id: Annotated[str, "The user the run acts for"],
        tenant_id: Annotated[str, "The run's tenant, empty for sysadmin and system runs"],
        token_scope: Annotated[list[str] | None, "The scope of the API token that started the run, if any"],
    ) -> dict[str, Any]:
        """The trace-level display of a run that owns its trace. Tenant and token scope each ride along as a tag
        (filterable in the Langfuse UI) and as metadata, but only when the run has one: sysadmin and system runs act
        outside any tenant, and only a run started with a scoped API token has a scope."""
        trace_tags = [topic.agent_class, topic.agent_id]
        if tenant_id:
            trace_tags.append(f"tenant:{tenant_id}")
        if token_scope is not None:
            trace_tags.append(cls.TOKEN_SCOPED_TAG)
        attributes: dict[str, Any] = {
            "langfuse.trace.name": f"🤖 {topic.agent_class}/{topic.agent_id}",
            "langfuse.trace.input": user_input,
            "langfuse.trace.tags": trace_tags,
            "langfuse.trace.metadata.agent_class": topic.agent_class,
            "langfuse.trace.metadata.agent_id": topic.agent_id,
            "langfuse.trace.metadata.run_id": topic.run_id,
            "langfuse.trace.metadata.display_id": topic.display_id,
            "langfuse.trace.metadata.tenant_id": tenant_id,
            "langfuse.user.id": user_id,
            "langfuse.session.id": topic.thread_id,
            "deployment.environment.name": "agent",
        }
        if token_scope is not None:
            attributes["langfuse.trace.metadata.token_scope"] = token_scope
        return attributes

    def trace_step_ok(self, span: Span):
        """Marks the step span as succeeded once its results are published. OpenTelemetry keeps an OK status final, so
        setting it before publishing would hide a result the broker refused."""
        span.set_status(StatusCode.OK)

    async def _set_semantic_attributes(self, span: Span, semantic_event: BaseEvent, topic: AgentInstanceTopic):
        """Extracts semantic conventions, usage details, and caches LLM output for the trace."""
        span.set_attributes(semantic_event.to_semantic_convention())

        if hasattr(semantic_event, "output_messages") and semantic_event.output_messages:
            output = semantic_event.output_messages[-1].content or ""
            await self.trace_store.store_output(topic.execution_context_id, output)

        if hasattr(semantic_event, "token_count_prompt") and hasattr(semantic_event, "token_count_completion"):
            usage_details = {
                "input": semantic_event.token_count_prompt or 0,
                "output": semantic_event.token_count_completion or 0,
                "total": semantic_event.token_count_total or 0,
            }
            span.set_attribute("langfuse.observation.usage_details", json.dumps(usage_details))

            if hasattr(semantic_event, "chat_model_name") and semantic_event.chat_model_name:
                span.set_attribute("langfuse.observation.model", semantic_event.chat_model_name)

    async def start_aitl_wrapper_span(
        self,
        caller_topic: AgentInstanceTopic,
        target_agent_class: str,
        target_agent_id: str,
        target_run_id: str,
        target_thread_id: str,
        start_event: StartEvent,
    ) -> Span:
        """Creates a wrapper span bridging the caller's step to the delegated agent's steps.

        The span uses openinference.span.kind=AGENT so it survives the OTEL
        Collector filter and appears in Langfuse. Its trace_id + span_id are
        stored in the target's TraceStore so the delegated agent can re-parent
        its step spans under this wrapper.
        """
        input_value = start_event.user_query if start_event.is_user_message_event else ""
        span = self.tracer.start_span(
            name=f"AITL -> {target_agent_class}/{target_agent_id}",
            kind=trace.SpanKind.INTERNAL,
            attributes={
                SpanAttributes.OPENINFERENCE_SPAN_KIND: OpenInferenceSpanKindValues.AGENT.value,
                SpanAttributes.SESSION_ID: caller_topic.thread_id,
                SpanAttributes.INPUT_VALUE: input_value,
            },
        )

        carrier: dict[str, str] = {}
        ctx = set_span_in_context(span)
        propagate.inject(carrier, context=ctx)

        target_topic = AgentInstanceTopic(
            agent_class=target_agent_class,
            agent_id=target_agent_id,
            thread_id=target_thread_id,
            run_id=target_run_id,
            display_id=caller_topic.display_id,
            event_id=caller_topic.event_id,
            event_type="control_event",
            event_name="StartEvent",
        )
        await self.trace_store.store_aitl_parent_context(target_topic.execution_context_id, carrier, target_agent_class)

        return span

    @staticmethod
    def close_aitl_wrapper_span(span: Span) -> None:
        """
        Ends the wrapper once the start is handed over. The delegated run answers through JetStream, possibly to
        another replica, so nothing here learns how it ended: its own step spans, parented under this one, carry the
        outcome, and no status is claimed before it is known.
        """
        span.end()

    async def _get_step_parent_context(self, topic: AgentInstanceTopic) -> trace.Context | None:
        """Resolves the parent context for a step span.

        Priority: AITL wrapper span > run-start context > None (ambient fallback).
        By using the saved run-start context, step spans stay in the original
        Langfuse trace even after HITL/BITL interruptions that would otherwise
        introduce a new trace from the API/bot HTTP request.
        """
        aitl_context = await self._get_aitl_parent_context(topic)
        if aitl_context is not None:
            return aitl_context

        carrier = await self.trace_store.get_run_context_carrier(topic.execution_context_id)
        if carrier is not None:
            return propagate.extract(carrier)

        return None

    async def _get_aitl_parent_context(self, topic: AgentInstanceTopic) -> trace.Context | None:
        """Reconstructs the AITL wrapper span as parent context for re-parenting.

        Returns None for non-AITL agents so the caller falls through to the
        run-start context. Checks agent_class to handle the share_run_id=True
        edge case where both agents share a TraceStore namespace.
        """
        eci = topic.execution_context_id
        carrier = await self.trace_store.get_aitl_parent_context(eci)
        if carrier is None:
            return None

        target_class = await self.trace_store.get_aitl_target_agent_class(eci)
        if target_class != topic.agent_class:
            return None

        return propagate.extract(carrier)

    def trace_step_error(
        self,
        span: Span,
        error: Exception,
        redactor: Annotated[SecretRedactor, "The run's decrypted config secrets, kept out of the status"],
    ):
        """Marks the step span as errored. The span is ended by the context manager. The status is redacted because
        the cloud pipeline keeps it even where it drops the span's input, and an error can quote a credential."""
        span.set_status(StatusCode.ERROR, redactor.redact_text(str(error)))
