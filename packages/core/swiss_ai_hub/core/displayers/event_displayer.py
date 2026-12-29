import json
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from llama_index.core.base.llms.types import ChatMessage, MessageRole, TextBlock, ThinkingBlock
from llama_index.core.callbacks import TokenCountingHandler
from llama_index.core.llms import LLM
from opentelemetry import trace

from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.displayers.stream.stream_processor import StreamProcessor
from swiss_ai_hub.core.displayers.stream.streamed_tool_calls import StreamedToolCalls
from swiss_ai_hub.core.displayers.stream.ticket_link_corrector import TicketLinkCorrector
from swiss_ai_hub.core.events.agent.cost.llm_cost_event import LLMCostEvent
from swiss_ai_hub.core.events.agent.display.chunk_event import ChunkEvent
from swiss_ai_hub.core.events.agent.display.display_event import DisplayEvent
from swiss_ai_hub.core.events.agent.display.notice_event import NoticeEvent
from swiss_ai_hub.core.events.agent.display.notice_kind import NoticeKind
from swiss_ai_hub.core.events.agent.display.notice_severity import NoticeSeverity
from swiss_ai_hub.core.events.agent.display.thought_event import ThoughtEvent
from swiss_ai_hub.core.events.agent.semantic.llm.llm_event import LLMEvent
from swiss_ai_hub.core.events.agent.semantic.llm.llm_stop_event import LLMStopEvent
from swiss_ai_hub.core.events.agent.semantic.llm.message import Message
from swiss_ai_hub.core.events.agent.user.response_schema import ResponseSchema
from swiss_ai_hub.core.generative_ai.resources.costs.llm_cost_tracker import LLMCostTracker
from swiss_ai_hub.core.generative_ai.resources.models.llm.llm_config import LLMConfig
from swiss_ai_hub.core.publishers.js_publisher import JSPublisher
from swiss_ai_hub.core.topic_managers.agents.agent_thread_topic_manager import AgentThreadTopicManager

logger = logging.getLogger(__name__)


def _flatten_dict(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten a nested dict into dot-delimited keys for OTel span attributes."""
    result: dict[str, Any] = {}
    for key, value in data.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            result.update(_flatten_dict(value, full_key))
        elif isinstance(value, list):
            for i, item in enumerate(value):
                if isinstance(item, dict):
                    result.update(_flatten_dict(item, f"{full_key}.{i}"))
                else:
                    result[f"{full_key}.{i}"] = item
        else:
            result[full_key] = value
    return result


class EventDisplayer:
    """
    A utility class responsible for publishing display-related events (e.g., chunks of output,
    reasoning thoughts, cost metrics) to the event stream. It integrates with tracing and ensures
    that each piece of output is captured as a `DisplayEvent` (or subclass) and sent to the corresponding
    subject.

    ### Why EventDisplayer?
    In conversational or generative AI workflows, you may produce intermediate outputs, reasoning steps,
    or cost metrics that should be visible in logs or UI streams. EventDisplayer:
    - Publishes these outputs as display events.
    - Flushes tokens or partial responses incrementally (like streaming chat responses).
    - Allows other services or UIs to subscribe to these display events and show them to users or operators.

    ### Tracing Integration
    Each display event is recorded in the current OTel span, adding trace attributes for observability.
    Developers can correlate displayed content with the execution flow in distributed traces.

    ### Example
    When an LLM is asked a question, `display_llm_stream` streams the model's reply line-by-line as `ChunkEvent`s.
    Another scenario: after completion, `display_llm_costs` publishes an `LLMCostEvent` summarizing token usage.

    """

    def __init__(
        self,
        publisher: Annotated[JSPublisher, "JSPublisher for sending events to JetStream"],
        topic_manager: Annotated[AgentThreadTopicManager, "Manages event subjects for a thread"],
        on_displayed: Annotated[
            Callable[[], Awaitable[None]] | None, "Called after each event, as a sign that the run is progressing"
        ] = None,
    ):
        self.publisher = publisher
        self.topic_manager = topic_manager
        self.on_displayed = on_displayed

    async def display_event(
        self,
        event: Annotated[DisplayEvent, "The display event to publish."],
        content: Annotated[str | None, "Optional human-readable content for tracing."] = None,
    ):
        """
        Publish a display event, optionally logging its content to the current trace span.
        Useful for any displayable output that needs to be consumed downstream (UI, logs, etc.).
        """
        subject = self.topic_manager.get_subject_for_display_event_in_thread(event.event_name, event.event_id)
        attributes = _flatten_dict(event.model_dump())

        current_span = trace.get_current_span()
        current_span.add_event(
            name=f"{event.event_name}: {content or json.dumps(attributes)}",
            attributes=attributes,
        )

        await self.publisher.publish_event(event, subject)
        if self.on_displayed is not None:
            await self.on_displayed()

    async def display_chunk(
        self,
        content: Annotated[str, "A partial piece of output"],
        model_name: Annotated[str, "Name of the model producing this chunk"],
    ):
        """
        Display a chunk of output (e.g., partial LLM response) as a ChunkEvent.
        This method helps in streaming responses as they are generated.
        """
        event = ChunkEvent(content=content, model_name=model_name)
        await self.display_event(event, content=content)

    async def display_notice(
        self,
        kind: Annotated[NoticeKind, "What the notice is about"],
        message: Annotated[str, "One line in the run's locale"],
        items: Annotated[list[str] | None, "The resources concerned, by the names the user knows"] = None,
        severity: Annotated[NoticeSeverity, "How clients style it"] = NoticeSeverity.INFO,
        hint: Annotated[str | None, "What the user can do about it"] = None,
    ) -> None:
        """Tell the user something about how the answer came about, which chat clients show apart from the answer.

        Never write such a note as a chunk: it then reads as the model's answer.
        """
        event = NoticeEvent(kind=kind, severity=severity, message=message, items=items or [], hint=hint)
        await self.display_event(event, content=message)

    async def display_thought(self, thought: Annotated[str, "The reasoning or thought content to display"]):
        """
        Publish an internal reasoning thought as a ThoughtEvent.
        Provides transparency into agent's internal logic or decision-making steps.
        """
        event = ThoughtEvent(content="", model_name="", reasoning_content=f"{thought}\n")
        await self.display_event(event, content=thought)

    async def display_llm_costs(
        self,
        model_name: Annotated[str, "Model name for cost attribution"],
        cost_tracker: Annotated[LLMCostTracker, "Tracks token usage and associated costs"],
        user: Annotated[UserIdentity | None, "Invoking user, tagged onto the event for per-user spend"] = None,
    ):
        """
        Publish LLM cost metrics as an LLMCostEvent.
        Useful at the end of a run to account for expenses and usage.
        """
        llm_cost_event = LLMCostEvent.from_llm_costs(
            llm_name=model_name,
            costs=cost_tracker.get_total_costs(),
            user=user,
        )
        await self.display_event(llm_cost_event)

    async def display_llm_stream(
        self,
        llm_config: Annotated[LLMConfig, "Configuration for the LLM (model name, parameters)."],
        llm: Annotated[LLM, "The LLM instance providing astream_chat functionality."],
        messages: Annotated[
            list[ChatMessage],
            "The chat messages (prompt + context) to send to the LLM.",
        ],
        as_stop_step: Annotated[bool, "Stop Agent after response finished streaming"] = False,
        tools: Annotated[
            list[dict[str, Any]] | None, "OpenAI-format tools the model may call instead of, or after, answering"
        ] = None,
        response_schema: Annotated[
            ResponseSchema | None,
            "The JSON shape the caller asked the answer in, sent as `response_format` to a model that supports it",
        ] = None,
        ticket_site: Annotated[
            str | None,
            "Where the tickets of the Jira behind the answer are, e.g. https://jira.acme.ch/jira. A link to a ticket "
            "that stands in none of the `messages` gets this address",
        ] = None,
    ) -> LLMEvent | LLMStopEvent:
        """
        Stream the LLM's response incrementally as chunked events, then return a final LLMEvent encapsulating
        the entire output.

        ### How it Works
        - Drives `llm.astream_chat(messages)` so generation never blocks the runner's event loop.
        - Maintains separate buffers for regular content and thinking content.
        - Flushes buffers when encountering sentence boundaries (.), newlines,
          or when buffer exceeds `max_buffer_length`.
        - Content within <think>...</think> tags is streamed live as ThoughtEvents.
        - With a `ticket_site`, corrects links to Jira tickets whose address the model made up. Tool calls keep them.
        - After streaming all chunks, retrieves token usage from `TokenCountingHandler`.
        - Keeps the last stop reason a chunk reported as `finish_reason`, so a caller can tell an answer the output
          limit cut short (`length`) from a complete one.
        - Keeps the thinking a provider streams apart from the text on a message with tool calls, for the next request
          of the tool loop. It is not shown.
        - Returns an LLMEvent summarizing the entire conversation (inputs + full output).

        ### Example
        If the LLM returns content with thinking, `display_llm_stream` will stream both
        ChunkEvents for regular content and ThoughtEvents for thinking content in real-time,
        then produce a final LLMEvent with the aggregate content.
        """
        link_corrector = (
            TicketLinkCorrector(ticket_site, [message.content or "" for message in messages]) if ticket_site else None
        )
        processor = StreamProcessor(self, llm_config.model_name, link_corrector)
        streamed_calls = StreamedToolCalls()
        thinking: list[str] = []
        finish_reason = None

        stream = await llm.astream_chat(messages, **EventDisplayer._answer_kwargs(llm, tools, response_schema))
        async for chunk in stream:
            await processor.process_chunk(chunk.delta)
            finish_reason = EventDisplayer._finish_reason_of(chunk) or finish_reason
            if tools:
                streamed_calls.add(chunk)
                thinking.append(EventDisplayer._thinking_of(chunk))

        aggregate_content = await processor.finalize()
        tool_calls = streamed_calls.calls()
        prompt_tokens, completion_tokens = self._extract_token_counts(llm)

        llm_event = self._create_llm_event(
            messages=messages,
            aggregate_content=aggregate_content,
            llm_config=llm_config,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason=finish_reason,
        )
        if tool_calls:
            llm_event.output_messages = [
                Message.from_llama_index(
                    ChatMessage(
                        role=MessageRole.ASSISTANT,
                        blocks=[ThinkingBlock(content="".join(thinking)), TextBlock(text=aggregate_content)],
                        additional_kwargs={"tool_calls": tool_calls},
                    )
                )
            ]

        if as_stop_step:
            return LLMStopEvent(**llm_event.model_dump())
        return llm_event

    @staticmethod
    def _answer_kwargs(
        llm: LLM, tools: list[dict[str, Any]] | None, response_schema: ResponseSchema | None
    ) -> dict[str, Any]:
        """A model without structured outputs gets no `response_format`: the conversation's completion corrects
        its answer into the shape instead of the gateway rejecting the call."""
        kwargs: dict[str, Any] = {"tools": tools} if tools else {}
        if response_schema is not None and getattr(llm, "should_use_structured_outputs", False):
            kwargs["response_format"] = response_schema.response_format()
        return kwargs

    @staticmethod
    def _finish_reason_of(chunk: Any) -> str | None:
        """The provider's stop reason on an OpenAI-shaped chunk. Only the last content chunk carries it; a usage-only
        chunk after it has no choices, and a fake or non-OpenAI stream has no raw chunk at all."""
        raw = getattr(chunk, "raw", None)
        choices = raw.get("choices") if isinstance(raw, dict) else getattr(raw, "choices", None)
        if not choices:
            return None
        first = choices[0]
        return first.get("finish_reason") if isinstance(first, dict) else getattr(first, "finish_reason", None)

    @staticmethod
    def _thinking_of(chunk: Any) -> str:
        """The piece of thinking LlamaIndex puts beside the text; a fake stream has no `additional_kwargs`."""
        return (getattr(chunk, "additional_kwargs", None) or {}).get("thinking_delta") or ""

    @staticmethod
    def _extract_token_counts(llm: LLM) -> tuple[int, int]:
        """Extract token counts from LLM handlers."""
        handlers = llm.callback_manager.handlers
        token_handler = next((h for h in handlers if isinstance(h, TokenCountingHandler)), None)

        if token_handler:
            return (token_handler.prompt_llm_token_count, token_handler.completion_llm_token_count)
        return (0, 0)

    @staticmethod
    def _create_llm_event(
        messages: list[ChatMessage],
        aggregate_content: str,
        llm_config: LLMConfig,
        prompt_tokens: int,
        completion_tokens: int,
        finish_reason: str | None = None,
    ) -> LLMEvent:
        """Create an LLMEvent with the provided information."""
        return LLMEvent(
            input_messages=[Message.from_llama_index(msg) for msg in messages],
            output_messages=[
                Message.from_string(role="assistant", content=aggregate_content, name=llm_config.model_name)
            ],
            invocation_parameters=llm_config.model_dump(),
            chat_model_name=llm_config.model_name,
            provider=llm_config.__class__.__name__,
            token_count_prompt=prompt_tokens,
            token_count_completion=completion_tokens,
            token_count_total=prompt_tokens + completion_tokens,
            finish_reason=finish_reason,
        )
