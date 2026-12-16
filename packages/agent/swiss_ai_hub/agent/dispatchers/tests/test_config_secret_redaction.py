"""Decrypted agent-config secrets stay out of step spans, span statuses, logs and the chat.

The dispatcher decrypts a profile's secrets right before validation (#1587), so every step that declares the config, or
one of its IMAP, MCP or Jira groups, holds the plaintext. Driven through a real `AgentDispatcher` and `AgentRunTracer`
on real OpenTelemetry spans, with publishing mocked, for each of the three secret-bearing configs.
"""

import json
import logging
from unittest.mock import AsyncMock, Mock

import pytest
from nats.js import JetStreamContext
from openinference.semconv.trace import SpanAttributes
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from pydantic import ValidationError
from swiss_ai_hub.core.agents import AgentConfig, StepConfig
from swiss_ai_hub.core.dispatcher import EventsAndKwargs
from swiss_ai_hub.core.events.agent import ExceptionEvent, StartEvent, StopEvent
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.imap import DraftEmailSettings, ImapClientConfig
from swiss_ai_hub.core.jira import JiraConnectionConfig
from swiss_ai_hub.core.mcp.mcp_client_config import McpClientConfig
from swiss_ai_hub.core.secrets import SecretRedactor
from swiss_ai_hub.core.topic_managers import AgentClassTopicManager
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.agents.imap_agent.configs.imap_agent_config import ImapAgentConfig
from swiss_ai_hub.agent.agents.mcp_react_agent import McpReactAgentConfig
from swiss_ai_hub.agent.agents.release_notes_agent import ReleaseNotesAgentConfig
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler
from swiss_ai_hub.agent.tracing.agent_run_tracer import AgentRunTracer
from swiss_ai_hub.agent.workflow.decorators.step import step

_SECRET = "hunter2-very-secret-credential"
_IDENTITY = {"agent_id": "profile", "name": LocaleString(en="Profile"), "description": LocaleString(en="Profile")}
_LLM = LLMConfig(model_name="text-generation/gemma-4-31B-it")


class _ConfiguredAgent(Agent):
    @step()
    async def use_step(self, event: StartEvent, config: AgentConfig, group: StepConfig | None = None) -> StopEvent:
        return StopEvent()

    @step()
    async def fail_step(self, event: StartEvent, config: AgentConfig, group: StepConfig | None = None) -> StopEvent:
        raise RuntimeError(f"login refused for {config.model_dump()}")


def _imap() -> tuple[AgentConfig, str]:
    config = ImapAgentConfig(
        **_IDENTITY,
        imap=ImapClientConfig(host="imap.test", username="a@test", password=_SECRET),
        draft=DraftEmailSettings(
            enable_draft=False,
            source_folder="Processed",
            batch_size=5,
            drafts_folder="Drafts",
            model_name="text-generation/test-model",
        ),
    )
    return config, "imap"


def _mcp() -> tuple[AgentConfig, str]:
    mcp = McpClientConfig(name="srv", url="https://mcp.example.com/mcp", auth_mode="api_key", api_key=_SECRET)
    return McpReactAgentConfig(**_IDENTITY, mcp=mcp, llm=_LLM), "mcp"


def _jira() -> tuple[AgentConfig, str]:
    jira = JiraConnectionConfig(base_url="https://jira.example.com", deployment="data_center", api_token=_SECRET)
    return ReleaseNotesAgentConfig(**_IDENTITY, llm=_LLM, jira=jira, project_keys=["ENG"]), "jira"


TOPIC = AgentInstanceTopic(
    agent_class="_ConfiguredAgent",
    agent_id="profile",
    thread_id="thread",
    display_id="display",
    run_id="run",
    event_type="control_event",
    event_name="StartEvent",
    event_id="event",
)


def _dispatcher(config: AgentConfig, group: str | None, exporter: InMemorySpanExporter) -> AgentDispatcher:
    topic_manager = Mock(spec=AgentClassTopicManager)
    topic_manager.get_stream = Mock(return_value=("stream", "agent._ConfiguredAgent.*"))
    dispatcher = AgentDispatcher(
        agent=_ConfiguredAgent,
        agent_config=config,
        nc=Mock(),
        js=Mock(spec=JetStreamContext),
        redis=Mock(get=AsyncMock(return_value=None)),
        topic_manager=topic_manager,
        locale_handler=Mock(spec=AgentLocaleHandler),
    )
    dispatcher.step_store = Mock(
        was_called_with_events=AsyncMock(return_value=False),
        report_execution_context_with_events=AsyncMock(),
        is_execution_context_crashed=AsyncMock(return_value=False),
    )
    trace_store = Mock(
        get_user_input=AsyncMock(return_value=""),
        get_user_id=AsyncMock(return_value=""),
        get_tenant_id=AsyncMock(return_value=""),
        get_token_scope=AsyncMock(return_value=None),
        get_output=AsyncMock(return_value=""),
        get_aitl_parent_context=AsyncMock(return_value=None),
        get_run_context_carrier=AsyncMock(return_value=None),
    )
    tracer = AgentRunTracer(trace_store)
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer.tracer = provider.get_tracer(__name__)
    dispatcher.agent_run_tracer = tracer
    kwargs = {"event": StartEvent(), "config": config}
    if group is not None:
        kwargs["group"] = getattr(config, group)
    dispatcher._build_method_kwargs = AsyncMock(return_value=EventsAndKwargs(events=[], kwargs=kwargs))
    dispatcher.publish_event = AsyncMock()
    return dispatcher


async def _execute(dispatcher: AgentDispatcher, config: AgentConfig, step_method) -> None:
    await dispatcher.execute_step(
        StartEvent(),
        step_method,
        {},
        RunContext.for_topic(dispatcher.redis, TOPIC),
        ThreadContext.for_topic(dispatcher.redis, TOPIC),
        TOPIC,
        config,
    )


def _with_decrypted_secrets(dispatcher: AgentDispatcher, config: AgentConfig) -> None:
    """What `_decrypted` leaves behind once a profile of this class held ciphertext."""
    dispatcher._secret_field_paths = type(config).secret_field_paths()


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.mark.parametrize("build", [_imap, _mcp, _jira], ids=["imap", "mcp", "jira"])
@pytest.mark.asyncio
async def test_step_span_input_carries_no_secret(build, exporter: InMemorySpanExporter) -> None:
    config, group = build()
    dispatcher = _dispatcher(config, group, exporter)
    _with_decrypted_secrets(dispatcher, config)

    await _execute(dispatcher, config, _ConfiguredAgent.use_step)

    (span,) = exporter.get_finished_spans()
    input_value = span.attributes[SpanAttributes.INPUT_VALUE]
    assert _SECRET not in input_value
    inputs = json.loads(input_value)
    assert inputs["config"][group] == inputs["group"]
    assert SecretRedactor.REDACTED in json.dumps(inputs["group"], ensure_ascii=False)
    assert span.status.status_code == StatusCode.OK


@pytest.mark.parametrize("build", [_imap, _mcp, _jira], ids=["imap", "mcp", "jira"])
@pytest.mark.asyncio
async def test_a_failing_step_quotes_no_secret_in_status_chat_or_log(
    build, exporter: InMemorySpanExporter, caplog: pytest.LogCaptureFixture
) -> None:
    config, group = build()
    dispatcher = _dispatcher(config, group, exporter)
    _with_decrypted_secrets(dispatcher, config)

    with caplog.at_level(logging.ERROR):
        await _execute(dispatcher, config, _ConfiguredAgent.fail_step)

    (span,) = exporter.get_finished_spans()
    assert span.status.status_code == StatusCode.ERROR
    assert _SECRET not in span.status.description
    assert SecretRedactor.REDACTED in span.status.description
    (exception,) = [call.args[0] for call in dispatcher.publish_event.await_args_list]
    assert isinstance(exception, ExceptionEvent)
    assert _SECRET not in exception.message
    assert "login refused" in caplog.text
    assert _SECRET not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.asyncio
async def test_spans_of_an_agent_without_secrets_are_unchanged(exporter: InMemorySpanExporter) -> None:
    config = AgentConfig(**_IDENTITY)
    dispatcher = _dispatcher(config, None, exporter)
    event = StartEvent()
    dispatcher._build_method_kwargs = AsyncMock(
        return_value=EventsAndKwargs(events=[], kwargs={"event": event, "config": config})
    )

    await _execute(dispatcher, config, _ConfiguredAgent.use_step)

    (span,) = exporter.get_finished_spans()
    expected = json.dumps({"event": event.to_trace_dict(), "config": config.model_dump()}, default=str)
    assert span.attributes[SpanAttributes.INPUT_VALUE] == expected


@pytest.mark.asyncio
async def test_a_failing_step_without_secrets_keeps_its_traceback(
    exporter: InMemorySpanExporter, caplog: pytest.LogCaptureFixture
) -> None:
    config = AgentConfig(**_IDENTITY)
    dispatcher = _dispatcher(config, None, exporter)

    with caplog.at_level(logging.ERROR):
        await _execute(dispatcher, config, _ConfiguredAgent.fail_step)

    assert any(record.exc_info is not None for record in caplog.records)


def _invalid_imap_config() -> ValidationError:
    dump = _imap()[0].model_dump()
    dump["imap"]["auth_method"] = _SECRET
    with pytest.raises(ValidationError) as raised:
        ImapAgentConfig.model_validate(dump)
    return raised.value


def test_a_config_validation_error_renders_no_input_values() -> None:
    error = _invalid_imap_config()

    assert _SECRET not in str(error)
    assert "imap.auth_method" in str(error)


def test_a_step_config_validation_error_renders_no_input_values() -> None:
    with pytest.raises(ValidationError) as raised:
        ImapClientConfig.model_validate({"host": "imap.test", "username": "a@test", "auth_method": _SECRET})

    assert _SECRET not in str(raised.value)


@pytest.mark.asyncio
async def test_an_unusable_config_is_logged_and_shown_by_field_without_its_value(
    exporter: InMemorySpanExporter, caplog: pytest.LogCaptureFixture
) -> None:
    config, group = _imap()
    dispatcher = _dispatcher(config, group, exporter)
    with caplog.at_level(logging.ERROR):
        await dispatcher._report_unusable_config(TOPIC, _invalid_imap_config())

    (exception,) = [call.args[0] for call in dispatcher.publish_event.await_args_list]
    assert "imap.auth_method" in exception.message
    assert _SECRET not in exception.message
    assert "imap.auth_method" in caplog.text
    assert _SECRET not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)
