import asyncio
import inspect
import logging
import math
import traceback
from collections.abc import Awaitable, Callable
from functools import partial
from http import HTTPStatus
from typing import Annotated, Any, cast, get_args, override

from bson import ObjectId
from nats.aio.client import Client as NATS
from nats.js import JetStreamContext
from opentelemetry import context as otel_context
from opentelemetry.trace import Span
from pydantic import ValidationError
from redis.asyncio import Redis
from swiss_ai_hub.core.agents import AgentConfig, StepConfig
from swiss_ai_hub.core.auth import AccessChecker, UserIdentity
from swiss_ai_hub.core.dispatcher import BaseDispatcher, EventsAndKwargs, TraceStore
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events import BaseEvent
from swiss_ai_hub.core.events.agent import (
    AgentDelegation,
    AgentInTheLoopExceptionEvent,
    AgentInTheLoopRequestEvent,
    AgentInTheLoopResponseEvent,
    AgentInTheLoopTimeoutEvent,
    BotInTheLoopRequestEvent,
    ControlEvent,
    DelegatedProgressEvent,
    ExceptionEvent,
    HumanInTheLoopRequestEvent,
    HumanInTheLoopResponseEvent,
    InTheLoopTimeoutEvent,
    MemoryStorageRequestedEvent,
    StartEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.exceptions import ModelGatewayErrorHandler
from swiss_ai_hub.core.form.form import Form
from swiss_ai_hub.core.form.normalization import transform_formkit_arrays
from swiss_ai_hub.core.generative_ai import AgentMemory, GatewayGuardrails
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.requester import RequestFailedError
from swiss_ai_hub.core.rpc import AgentConfigClient, CallableAgentsClient
from swiss_ai_hub.core.secrets import SecretEncryptionService, SecretRedactor
from swiss_ai_hub.core.streams import StreamManager
from swiss_ai_hub.core.topic_managers import AgentClassTopicManager, AgentThreadTopicManager, AgentTopicManager
from swiss_ai_hub.core.topics import AgentInstanceTopic, PartialAgentTopic
from swiss_ai_hub.core.topics.agents.agent_class_topic import AgentClassTopic

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.dispatchers.in_the_loop_deadlines import InTheLoopDeadlines
from swiss_ai_hub.agent.dispatchers.run_anonymisation import RunAnonymisation
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler
from swiss_ai_hub.agent.tracing.agent_run_tracer import AgentRunTracer

logger = logging.getLogger(__name__)


class AgentDispatcher(BaseDispatcher):
    """
    The AgentDispatcher builds on the BaseDispatcher and adds functionality that is only specific to agentic
    dispatchable workflows. These concepts are:

    1. **Context and State Management:**
        The AgentDispatcher uses `RunContext` and `ThreadContext` for state persistence.
        It interacts with `DistributedEventStore` and `StepStore` to track event
        histories and step execution counts across distributed environments.

    2. **Tracing and Telemetry:**
        Through `AgentRunTracer`, it logs start/end times of runs and steps, aiding observability.

    3. **Configuration Fetching via RPC:**
        When processing StartEvents, the dispatcher fetches the agent configuration from the API
        via NATS request-reply using the agent_id from the event. This decouples configuration
        management from event payloads.

        The fetched config is merged with non-configurable values (deployment-specific settings)
        from the local agent_config to produce the final runtime configuration.
    """

    _AGENT_CONFIG_KEY = "_agent_config"
    # Underscore-prefixed so it cannot collide with a StartEvent field of the same name when
    # StartEvent.to_context_dict() is later merged into RunContext.
    _AIHUB_HEADERS_KEY = "_aihub_headers"
    _DELEGATED_BY_KEY = "delegated_by"

    def __init__(
        self,
        agent: Annotated[type[Agent], "The agent class defining steps and logic."],
        agent_config: Annotated[
            AgentConfig, "Form-mode configuration with FormKit elements and non-configurable values."
        ],
        nc: Annotated[NATS, "NATS client for messaging."],
        js: Annotated[
            JetStreamContext,
            "JetStream context for persistent storage and event streams.",
        ],
        redis: Annotated[Redis, "Redis client for distributed storage."],
        topic_manager: Annotated[AgentClassTopicManager, "Manages event subjects for this agent instance."],
        locale_handler: Annotated[AgentLocaleHandler, "Manages localization for the agent."],
    ):
        super().__init__(nc, js, redis, topic_manager, AgentClassTopic, dispatch_entity_name=agent.__name__)
        self.agent = agent
        self.agent_config = agent_config
        self.locale_handler = locale_handler

        self.agent_config_type: type[AgentConfig] = self.agent_config.__class__

        # Pre-compute non-configurable values for merging with incoming configs
        self._non_configurable_values = agent_config.get_non_configurable_values()

        self.trace_store = TraceStore(redis)
        self.agent_run_tracer = AgentRunTracer(self.trace_store)

        # Client for fetching agent configuration via NATS RPC
        self._config_client = AgentConfigClient(nc=nc)
        self._callable_agents = CallableAgentsClient(nc=nc)
        # Filled by `_decrypted` on the first config holding ciphertext, never here: `secret_field_paths` builds the
        # form, which a config not overriding `as_form()` cannot do.
        self._secret_field_paths: set[str] | None = None

        self.in_the_loop_deadlines = InTheLoopDeadlines(js, topic_manager)

    @override
    async def start(self):
        """Makes sure the class's stream can hold in-the-loop deadlines, and delegated starts that expire, before the
        first request needs them."""
        stream_name, stream_subject = self.topic_manager.get_stream()
        await StreamManager(
            self.js,
            stream_name,
            stream_subject,
            extra_subjects=[self.topic_manager.get_subject_for_all_in_the_loop_deadlines()],
            allow_msg_schedules=True,
            allow_msg_ttl=True,
        ).ensure_stream_exists()
        await super().start()

    @override
    async def handle_event(
        self,
        event: Annotated[ControlEvent, "The incoming control event to handle."],
        topic: Annotated[AgentClassTopic, "The parsed topic of the event."],
    ):
        """
        Called whenever a new event arrives. This method:
        - Drops the answer or timeout of an in-the-loop request settled already, before it is stored, so a step
          reading the run's history never sees both.
        - Stores the event.
        - Manages the run's open-telemetry trace.
        - Handles run lifecycle changes (Start, Stop, Exception).
        - Checks for and triggers ready steps asynchronously.
        """
        run_context = RunContext.for_topic(self.redis, topic)
        if not await self._answered_by_run_user(event, run_context, topic):
            return
        if not await self.in_the_loop_deadlines.settles(event, run_context):
            return

        await super().handle_event(event, topic)

        thread_context = ThreadContext.for_topic(self.redis, topic)

        # Teardown must run before config resolution: it only needs the run id, and a redelivered
        # terminal event would otherwise fail on the config its first delivery already deleted. It is
        # also what lets the ExceptionEvent published for an unusable config retire its run at all —
        # that event would otherwise hit the very failure it reports.
        if event.is_stop_event or event.is_exception_event:
            logger.debug(f"Handling final event: {event.event_name}")
            await self._teardown_run(event, run_context, topic)
            return

        try:
            agent_config_dict = await self._resolve_agent_config_dict(event, run_context, topic)
            if agent_config_dict is None:
                return
            # Transform FormKit-style arrays (dict with numeric keys) to Python lists
            run_agent_config = self.agent_config_type.model_validate(
                self._decrypted(transform_formkit_arrays(agent_config_dict))
            )
        except Exception as unusable_config_exception:
            await self._report_unusable_config(topic, unusable_config_exception)
            return

        # Propagate X-AIHub-* request headers into RunContext so downstream steps can act on behalf
        # of the user. Written on every header-carrying event, not only StartEvent, so HITL/BITL
        # responses refresh the stored token instead of reusing a stale one. Written after the config
        # is resolved and validated, so a duplicate delivery or an unusable config returns before
        # re-creating deleted run-context keys. These are untrusted client input — a step must
        # validate a header before treating it as an identity claim.
        if event._aihub_headers:
            await run_context.set(self._AIHUB_HEADERS_KEY, event._aihub_headers)

        instance_topic = AgentInstanceTopic.from_agent_class_topic(
            agent_class_topic=topic,
            agent_id=run_agent_config.agent_id,
        )

        if event.is_in_the_loop_timeout_event:
            await self._display_fired_timeout(event, instance_topic)
            await self._stop_timed_out_callee(cast(InTheLoopTimeoutEvent, event), run_context, instance_topic)

        if event.is_start_event:
            await self._start_run(cast(StartEvent, event), run_context, instance_topic, run_agent_config)

        await self._trigger_ready_steps(event, run_context, thread_context, instance_topic, run_agent_config)
        await self.in_the_loop_deadlines.cancel_answered(event, run_context)

    @staticmethod
    async def _answered_by_run_user(
        event: Annotated[ControlEvent, "The incoming control event."],
        run_context: Annotated[RunContext, "Per-run context holding the run's user."],
        topic: Annotated[AgentClassTopic, "The parsed topic of the event."],
    ) -> bool:
        """A run's question is answered by the user who started it; another member of a shared thread cannot
        answer for them. The API stamps every answer it forwards, so a response without a responder was published
        by the platform itself, such as a process; it passes here, and a step that needs a person's answer, like the
        tool loop's approval step, refuses it itself."""
        if not event.is_hitl_response_event:
            return True
        responded_by = cast(HumanInTheLoopResponseEvent, event).responded_by
        run_user = await run_context.get("user")
        if responded_by is None or not run_user or run_user.get("id") == responded_by:
            return True
        logger.warning(f"Dropped {event.event_name} for run {topic.execution_context_id}: not answered by its user")
        return False

    async def _resolve_agent_config_dict(
        self,
        event: Annotated[ControlEvent, "The incoming non-terminal control event."],
        run_context: Annotated[RunContext, "Per-run context holding the resolved config."],
        topic: Annotated[AgentClassTopic, "The parsed topic of the event."],
    ) -> Annotated[dict[str, Any] | None, "The runtime config, or None when the delivery must be skipped."]:
        """
        Resolves the run's config, fetching it via RPC on a StartEvent and reading it back otherwise.
        Returns None for a redelivery that arrives after the run was already torn down.
        """
        if event.is_start_event:
            if await self._is_run_torn_down(topic.execution_context_id):
                self._log_skipped_duplicate(event, topic)
                return None

            # Before the config, so a run failing on its config still answers whoever delegated it.
            if (delegation := cast(StartEvent, event).delegated_by) is not None:
                await run_context.set(self._DELEGATED_BY_KEY, delegation.model_dump(mode="json"))
                if not await self._delegation_in_token_scope(cast(StartEvent, event), topic):
                    return None

            submitted_config = await self._config_client.fetch_config(
                agent_class=self.agent.__name__,
                agent_id=topic.agent_id,
            )

            # Deep merge: non-configurable values (from form-mode config) + configurable values (from submission)
            agent_config_dict = Form.deep_merge(self._non_configurable_values, submitted_config)
            await run_context.set(self._AGENT_CONFIG_KEY, agent_config_dict)
            return agent_config_dict

        agent_config_dict = await run_context.get(self._AGENT_CONFIG_KEY)
        if agent_config_dict is not None:
            return agent_config_dict

        if await self._is_run_torn_down(topic.execution_context_id):
            self._log_skipped_duplicate(event, topic)
            return None

        raise ValueError(f"No agent config found for event {event.event_name} and topic {topic}")

    def _decrypted(
        self, config: Annotated[dict[str, Any], "Runtime config as fetched, secrets encrypted"]
    ) -> dict[str, Any]:
        """Decrypted for validation only, so RunContext and the RPC reply keep the ciphertext. Only the secret paths are
        decrypted; ciphertext anywhere else stays inert."""
        if not self._holds_ciphertext(config):
            return config
        if self._secret_field_paths is None:
            self._secret_field_paths = self.agent_config_type.secret_field_paths()
        return SecretEncryptionService.from_settings().decrypt_paths(config, self._secret_field_paths)

    def _secret_redactor(self, config: Annotated[AgentConfig, "The run's config, secrets decrypted"]) -> SecretRedactor:
        """Built per step from the run's own config, since one dispatcher serves runs of many profiles at once. The
        secret paths are only known once a config held ciphertext; until then no config of this class has secrets."""
        if self._secret_field_paths is None:
            return SecretRedactor.none()
        return SecretRedactor.from_config(config.model_dump(), self._secret_field_paths)

    @classmethod
    def _holds_ciphertext(cls, value: Annotated[Any, "A config, or any value nested in one"]) -> bool:
        if isinstance(value, dict):
            return any(cls._holds_ciphertext(item) for item in value.values())
        if isinstance(value, list):
            return any(cls._holds_ciphertext(item) for item in value)
        return SecretEncryptionService.is_encrypted(value)

    async def _delegation_in_token_scope(
        self,
        start: Annotated[StartEvent, "A start another run delegated, carrying that run's user."],
        topic: Annotated[AgentClassTopic, "The parsed topic of the start."],
    ) -> bool:
        """
        Whether the scope of the API token behind the delegating run reaches this agent. A run outside it fails
        before its config is fetched, and the failure answers the delegating run like any other.

        Only delegated starts are checked here: the API checks the starts a token makes itself, and the memory
        writer, which a run hands its turn to without delegating, is not an agent the user chose.
        """
        token_scope = start.user.token_scope if start.user is not None else None
        if AccessChecker.scope_permits_agent(token_scope, self.agent.__name__, topic.agent_id):
            return True
        logger.warning(f"Refused delegated run {topic.execution_context_id}: outside the API token's scope")
        await self.publish_event(
            ExceptionEvent(
                message=f"{self.agent.__name__}/{topic.agent_id} is outside the scope of the API token that started "
                "this run. Add the agent to the token's scope to let the run call it."
            ),
            AgentInstanceTopic.from_agent_class_topic(agent_class_topic=topic, agent_id=topic.agent_id),
        )
        return False

    async def _report_unusable_config(
        self,
        topic: Annotated[AgentClassTopic, "The parsed topic of the event whose config could not be resolved."],
        cause: Annotated[Exception, "Why the config could not be fetched, merged or validated."],
    ) -> None:
        """
        Turns a config failure into an ExceptionEvent instead of letting it escape into the subscriber.

        A config is validated on every dispatched event, before any step runs, so a profile saved with a
        value the agent's own model rejects (the API validates submissions against a JSON Schema that
        cannot carry cross-field rules) would otherwise abort each event silently — the subscriber only
        logs, and the message is acked already — leaving the chat hanging forever with nothing to show.
        """
        message = f"Cannot resolve the configuration of {self.agent.__name__}/{topic.agent_id}, aborting the run"
        if isinstance(cause, ValidationError):
            # Pydantic renders the offending values, decrypted credentials included, into the error and its traceback.
            logger.error(f"{message}: {self._describe_config_failure(cause)}")
        else:
            logger.exception(f"{message}: {cause}")
        await self.publish_event(
            self._config_failure_event(cause),
            AgentInstanceTopic.from_agent_class_topic(agent_class_topic=topic, agent_id=topic.agent_id),
        )

    @classmethod
    def _config_failure_event(cls, cause: Annotated[Exception, "Why there is no usable config."]) -> ExceptionEvent:
        """An API that could not hand out the config says nothing about it, so it is unavailable, not invalid. The cause
        may also last, such as a stored profile that cannot be read, so the text does not call it temporary."""
        if isinstance(cause, TimeoutError | RequestFailedError):
            return ExceptionEvent(
                message="The agent could not load its configuration just now. Please try again in a moment. If it "
                "keeps happening, contact your administrator.",
                http_status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            )
        return ExceptionEvent(message=f"The agent configuration is invalid: {cls._describe_config_failure(cause)}")

    @staticmethod
    def _describe_config_failure(cause: Exception) -> str:
        """
        Reduces a validation failure to field locations and reasons.

        An agent config carries credentials — `ImapClientConfig.password` is a plain string — and
        Pydantic renders the offending value into `str(error)`. This text reaches the user's chat, so
        the values must not travel with it, neither here nor in the log line above.
        """
        if not isinstance(cause, ValidationError):
            return str(cause)
        return "; ".join(
            f"{'.'.join(str(location) for location in error['loc'])}: {error['msg']}"
            for error in cause.errors(include_url=False, include_input=False)
        )

    async def _start_run(
        self,
        event: Annotated[StartEvent, "The event opening the run."],
        run_context: Annotated[RunContext, "Per-run context to seed with the event payload."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
        run_agent_config: Annotated[AgentConfig, "The agent configuration for this run."],
    ) -> None:
        logger.debug(f"Handling StartEvent: {event.event_name}")

        await self.agent_run_tracer.trace_run_start(topic=topic, event=event)

        # Store any initial data from the StartEvent into run_context
        for key, value in event.to_context_dict().items():
            logger.debug(f"Setting key '{key}' in run_context")
            await run_context.set(key, value)

        inherited = await RunAnonymisation.remember_inherited(event, run_context)
        # A delegated run shares the delegating run's display, which already said so.
        if run_agent_config.anonymise is True and not inherited and isinstance(event, UserMessageEvent):
            locale = await run_context.get("locale", LocaleHandler.DEFAULT_LOCALE)
            displayer = EventDisplayer(self.js_publisher, topic_manager=self.get_topic_manager_for_thread(topic))
            await RunAnonymisation.show_notice(displayer, self.locale_handler.in_locale(locale))

    async def _trigger_ready_steps(
        self,
        event: Annotated[ControlEvent, "The event that may unblock waiting steps."],
        run_context: Annotated[RunContext, "Per-run context for state and configuration."],
        thread_context: Annotated[ThreadContext, "Per-thread context for longer-lived state."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
        run_agent_config: Annotated[AgentConfig, "The agent configuration for this run."],
    ) -> None:
        for step_method in self.agent.get_steps_waiting_for_event(type(event)):
            logger.debug(f"Checking step '{step_method.__name__}' for readiness")
            precondition_fn = getattr(step_method, Agent.PRECONDITION_FUNCTION_ANNOTATION, None)
            input_events = getattr(step_method, Agent.INPUT_EVENTS_ANNOTATION, set()) | getattr(
                precondition_fn, Agent.INPUT_EVENTS_ANNOTATION, set()
            )
            input_event_class_names = [event_class.event_name_from_class() for event_class in input_events]
            events = await self.event_store.get_events_of_multiple_types(
                topic.execution_context_id, input_event_class_names, until_event=event
            )
            if not await self.is_step_ready(
                event, step_method, events, run_context, thread_context, topic, run_agent_config
            ):
                continue

            logger.debug(f"Triggering step '{step_method.__name__}' due to event '{event.event_name}'")
            task = asyncio.create_task(
                self.execute_step(event, step_method, events, run_context, thread_context, topic, run_agent_config)
            )
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)

    @staticmethod
    def _log_skipped_duplicate(
        event: Annotated[ControlEvent, "The redelivered event."],
        topic: Annotated[AgentClassTopic, "Topic carrying the execution context id."],
    ) -> None:
        logger.info(
            f"Duplicate delivery of {event.event_name} after run {topic.execution_context_id} teardown, skipping"
        )

    async def _is_run_torn_down(self, execution_context_id: Annotated[str, "The run id to check."]) -> bool:
        return await self.step_store.is_execution_context_completed(
            execution_context_id
        ) or await self.step_store.is_execution_context_crashed(execution_context_id)

    async def _teardown_run(
        self,
        event: Annotated[ControlEvent, "The terminal (stop or exception) event."],
        run_context: Annotated[RunContext, "Per-run context to delete."],
        topic: Annotated[AgentClassTopic, "Topic carrying the execution context id."],
    ) -> None:
        """
        Tears down all run state. Idempotent under JetStream at-least-once redelivery: the
        completed/crashed marker recorded here outlives the deletes — ``StepStore`` keeps markers
        outside the namespace ``delete_all`` clears — so a second delivery finds it and returns.
        """
        execution_context_id = topic.execution_context_id
        if await self._is_run_torn_down(execution_context_id):
            logger.info(
                f"Duplicate delivery of terminal event {event.event_name} after run "
                f"{execution_context_id} teardown, skipping"
            )
            return

        await self._answer_delegating_run(event, run_context)
        await self.in_the_loop_deadlines.cancel_open(run_context)
        await run_context.delete_all()
        await self.event_store.delete_all(execution_context_id)
        await self.step_store.delete_all(execution_context_id)
        await self.trace_store.delete_all(execution_context_id)

        if event.is_exception_event:
            await self.step_store.mark_execution_context_as_crashed(execution_context_id)
        else:
            await self.step_store.mark_execution_context_as_completed(execution_context_id)

    async def _answer_delegating_run(
        self,
        event: Annotated[ControlEvent, "The terminal (stop or exception) event of this run."],
        run_context: Annotated[RunContext, "Per-run context, still holding the delegation."],
    ) -> None:
        """
        Hands this run's outcome to the run that delegated it, durably, so either side may restart meanwhile.

        The answer goes out under the caller's own response or exception class names, which this process need not
        have registered: the event is built as the closest class it knows and keeps those names, and the caller,
        whose steps wait for exactly that class, deserializes it as such.
        """
        delegation_data = await run_context.get(self._DELEGATED_BY_KEY)
        if not delegation_data:
            return
        delegation = AgentDelegation.model_validate(delegation_data)
        if event.is_stop_event:
            names, outcome = delegation.response_event_names, {"stop_event": event}
        else:
            names, outcome = delegation.exception_event_names, {"exception_event": event}
        answer = BaseEvent.deserialize_event(
            {
                "_event_name": names[0],
                "_parent_event_names": names,
                "request_event_id": delegation.request_event_id,
                **outcome,
            }
        )
        await self._publish_on(answer, AgentThreadTopicManager.from_agent_topic(delegation.caller))

    async def _delegations_waiting_on(
        self, run_context: Annotated[RunContext, "The context of the run others may wait for."]
    ) -> list[AgentDelegation]:
        """
        The delegations up the chain whose deadline this run's progress moves: the one that started this run, and those
        its caller answers in turn. They never change during a run, so a step reads them once, not per streamed token.
        """
        waiting = []
        delegation_data = await run_context.get(self._DELEGATED_BY_KEY)
        while delegation_data:
            delegation = AgentDelegation.model_validate(delegation_data)
            if delegation.deadline is not None:
                waiting.append(delegation)
            delegation_data = await RunContext.for_topic(self.redis, delegation.caller).get(self._DELEGATED_BY_KEY)
        return waiting

    async def _report_progress(
        self, waiting: Annotated[list[AgentDelegation], "The delegations waiting on the progressing run."]
    ) -> None:
        for delegation in waiting:
            await self.in_the_loop_deadlines.extend(delegation)

    async def _show_step_to_delegating_run(
        self,
        step_method: Annotated[Callable, "The step about to run."],
        run_context: Annotated[RunContext, "Per-run context, holding the delegation if there is one."],
        topic: Annotated[AgentInstanceTopic, "This run."],
    ) -> None:
        """A run a model called as a tool has a display nobody watches, so its steps are shown under that tool call."""
        delegation_data = await run_context.get(self._DELEGATED_BY_KEY)
        if not delegation_data or not delegation_data.get("tool_call_id"):
            return
        delegation = AgentDelegation.model_validate(delegation_data)
        locale = await run_context.get("locale", LocaleHandler.DEFAULT_LOCALE)
        name = getattr(step_method, Agent.STEP_NAME_ANNOTATION, None)
        progress = DelegatedProgressEvent(
            request_event_id=delegation.request_event_id,
            tool_call_id=delegation.tool_call_id,
            agent_class=topic.agent_class,
            agent_id=topic.agent_id,
            step=name.in_locale(locale) if name else step_method.__name__.replace("_", " "),
        )
        await self._publish_on(progress, AgentThreadTopicManager.from_agent_topic(delegation.caller))

    async def _display_fired_timeout(
        self,
        event: Annotated[ControlEvent, "A timeout event NATS delivered at its deadline."],
        topic: Annotated[AgentInstanceTopic, "The run it belongs to."],
    ) -> None:
        """A scheduled message reaches JetStream consumers only, so the chat and the event history get the display
        copy from here."""
        topic_manager = self.get_topic_manager_for_thread(topic)
        subject = topic_manager.get_subject_for_display_event_in_thread(event.event_name, event.event_id)
        await self.nc_publisher.publish_event(event, subject)

    async def _stop_timed_out_callee(
        self,
        timeout: Annotated[InTheLoopTimeoutEvent, "A timeout that settled its request."],
        run_context: Annotated[RunContext, "The asking run's context, holding the callee of an agent request."],
        topic: Annotated[AgentInstanceTopic, "The asking run."],
    ) -> None:
        """
        Ends the run an agent request timed out on: the asking run has moved on without it, so anything it still did
        would be work and side effects nobody waits for. Its dispatcher tears it down on the exception, and the answer
        that teardown sends back finds the request settled by this timeout and is dropped.
        """
        callee = await self.in_the_loop_deadlines.callee_of(timeout, run_context)
        if callee is None:
            return
        waited_seconds = cast(AgentInTheLoopTimeoutEvent, timeout).max_timeout_seconds or timeout.timeout_seconds
        stop = ExceptionEvent(
            message=f"{topic.agent_class}/{topic.agent_id} stopped waiting after {waited_seconds:g} s"
        )
        await self._publish_on(stop, AgentThreadTopicManager.from_agent_topic(callee))

    @override
    async def is_step_ready(
        self,
        trigger_event: Annotated[ControlEvent, "The event that caused this step to trigger."],
        step_method: Annotated[Callable, "The step method to check."],
        events: Annotated[dict[str, list[ControlEvent]], "All events for this run, keyed by event name."],
        run_context: Annotated[RunContext, "Per-run context for state and configuration."],
        thread_context: Annotated[ThreadContext, "Per-thread context for longer-lived state."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
        agent_config: Annotated[AgentConfig, "The agent configuration for this run."],
    ) -> bool:
        """
        Checks if a step can be run given the current state (events available, max executions, etc.).

        It verifies:
        - The run hasn't crashed.
        - All required input events are available in the needed quantities.

        Returns True if the step can execute, False otherwise.
        """
        # Must be first thing to be checked, as it ensures execution has not crashed
        if not await self._step_meets_basic_execution_requirements(step_method, events, topic):
            return False

        max_executions = getattr(step_method, Agent.MAX_EXECUTION_PER_RUN_ANNOTATION, None)
        if max_executions is not None:
            execution_count = await self.step_store.get_execution_count(
                topic.execution_context_id, step_method.__name__
            )
            if execution_count >= max_executions:
                logger.debug(
                    f"[{step_method.__name__}] Max executions reached ({execution_count}/{max_executions}), skipping."
                )
                return False

        precondition_fn: Callable[..., Awaitable[bool]] | None = getattr(
            step_method, Agent.PRECONDITION_FUNCTION_ANNOTATION, None
        )

        if precondition_fn:
            precondition_events_and_kwargs = await self._build_method_kwargs(
                trigger_event, precondition_fn, events, run_context, thread_context, topic, agent_config
            )
            is_ready = await precondition_fn(**precondition_events_and_kwargs.kwargs)
            if not is_ready:
                logger.debug(f"[{step_method.__name__}] Ready function returned False, skipping.")
                return False

        logger.debug(f"[{step_method.__name__}] All specific input requirements satisfied.")
        return True

    @override
    async def execute_step(
        self,
        trigger_event: Annotated[ControlEvent, "The event that caused this step to trigger."],
        step_method: Annotated[Callable, "The step method to execute."],
        events: Annotated[dict[str, list[ControlEvent]], "All events for this run, keyed by event name."],
        run_context: Annotated[RunContext, "Per-run context for state and configuration."],
        thread_context: Annotated[ThreadContext, "Per-thread context for longer-lived state."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
        agent_config: Annotated[AgentConfig, "The agent configuration for this run."],
    ):
        """
        Executes a step method:
        1. Increments step execution count to avoid race conditions in distributed environments.
        2. Constructs kwargs by retrieving appropriate events and other dependencies.
        3. Calls the step method on a new agent instance.
        4. Publishes any output events from the step.

        On errors:
        - Logs the exception.
        - Publishes an ExceptionEvent if `_stop_on_error` is True.
        """
        max_executions = getattr(step_method, Agent.MAX_EXECUTION_PER_RUN_ANNOTATION, None)

        if max_executions is not None:
            await self.step_store.increment_execution_count(topic.execution_context_id, step_method.__name__)

        events_and_kwargs: EventsAndKwargs = await self._build_method_kwargs(
            trigger_event,
            step_method,
            events,
            run_context,
            thread_context,
            topic,
            agent_config,
        )

        # Ensure step is not executed twice with the exact same input events
        duplicated_run = await self.step_store.was_called_with_events(
            topic.execution_context_id, step_method.__name__, events_and_kwargs.events
        )
        if duplicated_run:
            logger.debug(f"Skipping step '{step_method.__name__}' as it has already been called with the same events.")
            return

        await self.step_store.report_execution_context_with_events(
            topic.execution_context_id, step_method.__name__, events_and_kwargs.events
        )
        await self._show_step_to_delegating_run(step_method, run_context, topic)
        await self._report_progress(await self._delegations_waiting_on(run_context))

        agent_instance = self.agent()
        guardrails = await RunAnonymisation.requested_guardrails(agent_config, run_context)

        # Every LLM call the step makes, its delegations and memory writes included, reads the guardrails from here.
        with GatewayGuardrails.requesting(*guardrails):
            await self._run_step(
                step_method,
                agent_instance,
                events_and_kwargs,
                run_context,
                topic,
                self._secret_redactor(agent_config),
            )

    async def _run_step(
        self,
        step_method: Annotated[Callable, "The step method to execute."],
        agent_instance: Annotated[Agent, "A fresh instance of the agent, as steps are stateless."],
        events_and_kwargs: Annotated[EventsAndKwargs, "The step's resolved arguments."],
        run_context: Annotated[RunContext, "Holds the user's language."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
        redactor: Annotated[SecretRedactor, "The run's decrypted config secrets, kept out of spans and logs."],
    ) -> None:
        async with self.agent_run_tracer.trace_step_start(
            topic, step_method, events_and_kwargs.kwargs, redactor
        ) as step_span:
            try:
                result = await step_method(agent_instance, **events_and_kwargs.kwargs)
            except Exception as e:
                await self._report_step_failure(step_method, e, run_context, topic, step_span, redactor)
                return

            # Always finalize the span so Langfuse receives trace metadata (name, session,
            # user) even for steps that return None (e.g. side-effect-only steps).
            result_events = self._normalize_step_result(result)
            await self.agent_run_tracer.trace_step_stop(step_span, result_events, topic, redactor)
            # A run stopped while this step ran must not act on its result, such as delegating to yet another agent.
            if await self.step_store.is_execution_context_crashed(topic.execution_context_id):
                logger.info(f"Dropped the result of {step_method.__name__}: run {topic.execution_context_id} ended")
                return

            # A result the broker refuses (one above its payload limit) fails the step like an exception
            # inside it: otherwise nothing ends the run and the chat waits forever.
            try:
                for event in result_events or []:
                    await self._handle_step_result_event(event, topic)
            except Exception as e:
                await self._report_step_failure(step_method, e, run_context, topic, step_span, redactor)
                return
            self.agent_run_tracer.trace_step_ok(step_span)

    async def _report_step_failure(
        self,
        step_method: Annotated[Callable, "The step that failed."],
        error: Annotated[Exception, "What it failed with, raised by the step or by publishing its result."],
        run_context: Annotated[RunContext, "Holds the user's language."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
        step_span: Annotated[Span, "The step's span, marked as failed."],
        redactor: Annotated[SecretRedactor, "The run's decrypted config secrets, kept out of spans and logs."],
    ) -> None:
        self.agent_run_tracer.trace_step_error(step_span, error, redactor)
        # The SDK wraps a gateway failure as "Error code: N - {…}", which is what both the
        # log line and the chat UI used to show. Unwrapping it here is what makes an agent
        # error say "Invalid model name passed in model=…" instead.
        cause = redactor.redact_text(ModelGatewayErrorHandler.cause_of(error))
        if getattr(step_method, Agent.STOP_ON_ERROR_ANNOTATION, False):
            await self.publish_event(await self._step_failure_event(error, cause, run_context), topic)
        # One record, not two: this used to log the exception twice — once bare, once with
        # the step name — so every agent failure arrived in the backend as two identical
        # tracebacks, doubling both the volume and any count taken from it. The run id is
        # on the record because a traceback that cannot be tied to a run is not actionable.
        message = f"Step '{step_method.__name__}' failed in run {topic.execution_context_id}: {cause}"
        traceback_text = "".join(traceback.format_exception(error))
        if redactor.reveals(traceback_text):
            # The record's exc_info would render the secret again, so the traceback goes in redacted as text.
            logger.error(f"{message}\n{redactor.redact_text(traceback_text)}")
            return
        logger.exception(message)

    @staticmethod
    async def _step_failure_event(
        error: Annotated[Exception, "What the step failed with."],
        cause: Annotated[str, "The redacted cause, as the log shows it."],
        run_context: Annotated[RunContext, "Holds the user's language."],
    ) -> ExceptionEvent:
        if not ModelGatewayErrorHandler.is_overloaded(error):
            return ExceptionEvent(message=cause)
        t = LocaleHandler(await run_context.get("locale", LocaleHandler.DEFAULT_LOCALE))
        return ExceptionEvent(
            message=ModelGatewayErrorHandler.user_message(error, t), http_status_code=HTTPStatus.SERVICE_UNAVAILABLE
        )

    @staticmethod
    def _normalize_step_result(result: Any) -> list[BaseEvent] | None:
        if not result:
            return None
        if not isinstance(result, list):
            return [result]
        return result

    @staticmethod
    def _complete_request_event_topic(event: BaseEvent, topic: AgentInstanceTopic) -> None:
        if event.is_hitl_request_event:
            logger.debug(f"Handling special event: HumanInTheLoopRequestEvent: {event.event_name}")
        elif event.is_bitl_request_event:
            logger.debug(f"Handling special event: BotInTheLoopRequestEvent: {event.event_name}")
        else:
            return
        event.topic = AgentInstanceTopic.from_partial_topic(
            partial_topic=event.topic,
            agent_class=topic.agent_class,
            agent_id=topic.agent_id,
            run_id=topic.run_id,
            thread_id=topic.thread_id,
            display_id=topic.display_id,
            event_id=event.event_id,
        )

    async def _handle_step_result_event(self, event: BaseEvent, topic: AgentInstanceTopic) -> None:
        self._complete_request_event_topic(event, topic)
        if event.is_aitl_request_event:
            logger.debug(f"Handling special event: AgentInTheLoopRequestEvent: {event.event_name}")
            await self.trigger_agent_in_the_loop(cast(AgentInTheLoopRequestEvent, event), topic)
        elif event.is_hitl_request_event and await self._is_called_as_a_tool(topic):
            await self.publish_event(
                ExceptionEvent(
                    message=f"{topic.agent_class}/{topic.agent_id} needs to ask the user, which an agent "
                    f"called as a tool cannot: {cast(HumanInTheLoopRequestEvent, event).question}"
                ),
                topic,
            )
            return
        elif event.is_hitl_request_event or event.is_bitl_request_event:
            await self.in_the_loop_deadlines.arm(
                cast(HumanInTheLoopRequestEvent | BotInTheLoopRequestEvent, event),
                self.get_topic_manager_for_thread(topic),
                RunContext.for_topic(self.redis, topic),
            )
        # Publish the event before delegating memory storage: MemoryStorageRequestedEvent doubles as the
        # stop-gate marker, so publishing it first means a failed writer publish (NATS blip) surfaces as a
        # dropped write on a run that still completes — not a run wedged forever waiting for the marker.
        await self.publish_event(event, topic)
        if event.is_memory_storage_request_event:
            logger.debug(f"Handling special event: MemoryStorageRequestedEvent: {event.event_name}")
            await self.trigger_memory_storage(cast(MemoryStorageRequestedEvent, event), topic)

    async def _is_called_as_a_tool(self, topic: Annotated[AgentInstanceTopic, "This run."]) -> bool:
        """Whether a model in another run called this one as a tool, so nobody sees what it shows."""
        delegation_data = await RunContext.for_topic(self.redis, topic).get(self._DELEGATED_BY_KEY)
        return bool(delegation_data and delegation_data.get("tool_call_id"))

    async def trigger_memory_storage(
        self,
        event: Annotated[MemoryStorageRequestedEvent, "The detached memory-storage delegation request."],
        topic: Annotated[AgentInstanceTopic, "The caller run's topic (used only for logging context)."],
    ) -> None:
        """
        Fire-and-forget delegation to the memory-writer agent.

        Publishes the wrapped start event to the writer's subject on a fresh, independent execution context
        (own thread/display/run ids), so the caller's stop-time cleanup never touches it. Unlike
        `trigger_agent_in_the_loop`, NO response subscription is opened — the writer runs to its own StopEvent
        and cleans itself up, with nothing routed back to the caller. The `MemoryStorageRequestedEvent` itself
        is still published to the caller topic by `publish_event`, where its control copy serves as the
        stop-gate marker and its display copy shows the delegation in the event history.

        The publish is done in a **detached OTEL context** so the writer starts its own root Langfuse trace.
        Otherwise `js_publisher.with_trace_context()` would inject the caller's span context into the message
        headers, and the writer's subscriber would activate it as the parent — nesting the writer's run inside
        the caller's trace (mixing the RAG steps into the writer trace).
        """
        writer_topic = AgentInstanceTopic.from_partial_topic(
            partial_topic=PartialAgentTopic(
                agent_id=event.target_agent_id,
                agent_class=event.target_agent_class,
                event_type=AgentTopicManager.CONTROL_EVENT,
                event_name=event.start_event.event_name,
                event_id=str(ObjectId()),
            ),
            thread_id=str(ObjectId()),
            display_id=str(ObjectId()),
            run_id=str(ObjectId()),
        )
        subject = writer_topic.to_subject()
        logger.debug(f"Delegating memory storage to writer subject {subject}")
        detached_context_token = otel_context.attach(otel_context.Context())
        try:
            await self.js_publisher.publish_event(event.start_event, subject)
        finally:
            otel_context.detach(detached_context_token)

    @override
    async def publish_event(
        self,
        event: Annotated[BaseEvent, "The event to publish."],
        topic: Annotated[AgentInstanceTopic, "Current run/thread topic context."],
    ):
        """
        Publishes a given event (Control or Display) to the correct subject.
        Uses the per-thread topic manager to form the right event subject and publishes via JSPublisher.
        """
        await self._publish_on(event, self.get_topic_manager_for_thread(topic))

    async def _publish_on(
        self,
        event: Annotated[BaseEvent, "The event to publish."],
        topic_manager: Annotated[AgentThreadTopicManager, "The run the event belongs to, this one or another."],
    ) -> None:
        if event.is_control_event:
            subject = topic_manager.get_subject_for_control_event_in_thread(event.event_name, event.event_id)
            await self.js_publisher.publish_event(event, subject)
        if event.is_display_event:
            subject = topic_manager.get_subject_for_display_event_in_thread(event.event_name, event.event_id)
            await self.nc_publisher.publish_event(event, subject)

    async def _build_method_kwargs(
        self,
        trigger_event: Annotated[ControlEvent, "The event that caused this step to trigger."],
        method: Annotated[Callable, "The method to prepare the args for."],
        events: Annotated[dict[str, list[ControlEvent]], "All events for this run, keyed by event name."],
        run_context: Annotated[RunContext, "Per-run context for state and configuration."],
        thread_context: Annotated[ThreadContext, "Per-thread context for longer-lived state."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
        agent_config: Annotated[AgentConfig, "The agent configuration for this run."],
    ) -> EventsAndKwargs:
        step_signature = inspect.signature(method)
        events_and_kwargs: EventsAndKwargs = self._build_event_kwargs(trigger_event, method, events)
        step_configs: dict[type[StepConfig], StepConfig] = agent_config.get_step_configs()

        for param in step_signature.parameters.values():
            param_value = await self._get_parameter_value(
                param, step_configs, agent_config, run_context, thread_context, topic
            )
            if param_value is not None:
                events_and_kwargs.kwargs[param.name] = param_value

        return events_and_kwargs

    async def _get_parameter_value(
        self,
        param: Annotated[inspect.Parameter, "Parameter from the step method signature."],
        step_configs: Annotated[dict[type[StepConfig], StepConfig], "Step configurations for the agent."],
        agent_config: Annotated[AgentConfig, "The agent configuration for this run."],
        run_context: Annotated[RunContext, "Per-run context for state and configuration."],
        thread_context: Annotated[ThreadContext, "Per-thread context for longer-lived state."],
        topic: Annotated[AgentInstanceTopic, "Topic info for the current run and thread."],
    ) -> Annotated[Any, "The value to inject for the parameter."]:
        if step_configs.get(param.annotation):
            return step_configs[param.annotation]

        if (config := self._config_for_form_parameter(param, agent_config)) is not None:
            return config

        if param.annotation == type[Agent]:
            return self.agent

        if param.annotation == RunContext:
            return run_context

        if param.annotation == ThreadContext:
            return thread_context

        if param.annotation == Redis:
            return self.redis

        if AccessChecker in (param.annotation, *get_args(param.annotation)):
            # A run without a user gets None, so the step keeps its profile's scope.
            user_data = await run_context.get("user")
            if not user_data:
                return None
            return await asyncio.to_thread(AccessChecker.from_user, UserIdentity.model_validate(user_data))

        # Matched through the union members too: the programmatically-started agents annotate this
        # `UserIdentity | None`, and an equality check against the bare class silently misses them —
        # the kwarg is then dropped and the parameter keeps its `= None` default, so the run bills the
        # master key while looking correctly wired.
        if UserIdentity in (param.annotation, *get_args(param.annotation)):
            # Written by handle_event from the StartEvent's own fields, so this is only populated for
            # start events that carry a user — programmatic starts leave it absent.
            user_data = await run_context.get("user")
            return UserIdentity.model_validate(user_data) if user_data else None

        if CallableAgentsClient in (param.annotation, *get_args(param.annotation)):
            return self._callable_agents

        if param.annotation == EventDisplayer:
            waiting = await self._delegations_waiting_on(run_context)
            return EventDisplayer(
                self.js_publisher,
                topic_manager=self.get_topic_manager_for_thread(topic),
                on_displayed=partial(self._report_progress, waiting),
            )

        if param.annotation in [LocaleHandler, AgentLocaleHandler]:
            locale = await run_context.get("locale", LocaleHandler.DEFAULT_LOCALE)
            return self.locale_handler.in_locale(locale)

        if param.annotation == AgentMemory:
            locale = await run_context.get("locale", LocaleHandler.DEFAULT_LOCALE)
            return AgentMemory(
                agent_config=agent_config,
                agent_class=self.agent.__name__,
                t=self.locale_handler.in_locale(locale),
                llm_model_name=agent_config.memory_llm_model_name,
            )

        if param.annotation in [AgentInstanceTopic, AgentClassTopic, PartialAgentTopic]:
            return topic

        return None

    def _config_for_form_parameter(
        self,
        param: Annotated[inspect.Parameter, "Parameter from the step method signature."],
        agent_config: Annotated[AgentConfig, "The agent configuration for this run."],
    ) -> AgentConfig | None:
        """A shared step names the form mixin it needs; the run's concrete config carries every mixin it lists."""
        annotation = param.annotation
        if not inspect.isclass(annotation) or not issubclass(annotation, Form) or annotation is Form:
            return None
        if issubclass(self.agent_config_type, annotation):
            logger.debug(f"Injected dynamic configuration for parameter '{param.name}' of type '{annotation.__name__}'")
            return agent_config
        if issubclass(annotation, AgentConfig):
            raise ValueError(
                f"Expected a config deriving from '{annotation.__name__}' for parameter "
                f"'{param.name}', but this blueprint runs on '{self.agent_config_type.__name__}'."
            )
        return None

    def get_topic_manager_for_thread(
        self, topic: Annotated[AgentInstanceTopic, "Topic identifying the run/thread."]
    ) -> AgentThreadTopicManager:
        """
        Returns a thread-specific topic manager derived from the agent's instance topic manager.
        Useful for publishing thread-scoped events.
        """
        return AgentThreadTopicManager.from_agent_class_topic_manager(
            topic_manager=self.topic_manager,
            agent_id=topic.agent_id,
            thread_id=topic.thread_id,
            display_id=topic.display_id,
            run_id=topic.run_id,
        )

    @staticmethod
    async def _carry_token_scope(
        start_event: Annotated[StartEvent, "The start a step built for the agent it delegates to."],
        run_context: Annotated[RunContext, "The delegating run's context, holding its user."],
    ) -> None:
        """A run started with a scoped API token hands its own user to every run it delegates to, whatever user the
        step put on the start, so no step can drop the scope. A run without a scope leaves the start as the step
        built it."""
        run_user = await run_context.get("user")
        if run_user and run_user.get("token_scope") is not None:
            start_event.user = UserIdentity.model_validate(run_user)

    async def trigger_agent_in_the_loop(
        self,
        aitl_request_event: Annotated[AgentInTheLoopRequestEvent, "The delegation a step returned."],
        topic: Annotated[AgentInstanceTopic, "The delegating run."],
    ) -> None:
        """
        Starts the delegated agent's run, marked as delegated by this one.

        Nothing here waits for the answer: the delegated run's own dispatcher publishes it into this run when it
        stops or fails (`_answer_delegating_run`), through JetStream, and a deadline, when the request has one, is
        armed before the start is published.
        """
        run_context = RunContext.for_topic(self.redis, topic)
        own_delegation = await run_context.get(self._DELEGATED_BY_KEY)
        depth = AgentDelegation.model_validate(own_delegation).depth + 1 if own_delegation else 1

        target_topic = AgentInstanceTopic.from_partial_topic(
            partial_topic=aitl_request_event.other_agent_topic,
            thread_id=topic.thread_id if aitl_request_event.share_thread_id else str(ObjectId()),
            display_id=topic.display_id if aitl_request_event.share_display_id else str(ObjectId()),
            run_id=str(ObjectId()),
        )
        aitl_request_event.other_agent_topic = target_topic
        deadline = await self.in_the_loop_deadlines.arm(
            aitl_request_event, self.get_topic_manager_for_thread(topic), run_context
        )
        start_event = aitl_request_event.start_event
        await self._carry_token_scope(start_event, run_context)
        start_event.delegated_by = AgentDelegation(
            caller=topic,
            request_event_id=aitl_request_event.event_id,
            depth=depth,
            response_event_names=(
                aitl_request_event.response or AgentInTheLoopResponseEvent
            ).parent_event_names_from_class(),
            exception_event_names=(
                aitl_request_event.exception or AgentInTheLoopExceptionEvent
            ).parent_event_names_from_class(),
            tool_call_id=aitl_request_event.tool_call_id,
            deadline=deadline,
        )

        aitl_wrapper_span = await self.agent_run_tracer.start_aitl_wrapper_span(
            caller_topic=topic,
            target_agent_class=target_topic.agent_class,
            target_agent_id=target_topic.agent_id,
            target_run_id=target_topic.run_id,
            target_thread_id=target_topic.thread_id,
            start_event=start_event,
        )
        subject = target_topic.to_subject()
        logger.debug(f"Publishing to Agent in the Loop to subject {subject}")
        # A start nobody picked up by the deadline expires, so an agent back online later does not run it for nobody.
        ttl_seconds = math.ceil(aitl_request_event.timeout_seconds) if aitl_request_event.timeout_seconds else None
        await self.js_publisher.publish_event(
            start_event, subject, RunAnonymisation.delegation_headers(), ttl_seconds=ttl_seconds
        )
        self.agent_run_tracer.close_aitl_wrapper_span(aitl_wrapper_span)
