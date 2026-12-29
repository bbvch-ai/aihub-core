import asyncio
import json
from collections.abc import Callable

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import Message, TextContent, ToolDefinition, ToolLoopCondensedEvent, ToolLoopState
from swiss_ai_hub.core.generative_ai import LLMConfig, estimate_prompt_tokens
from swiss_ai_hub.core.i18n import LocaleHandler

SUMMARY_WORDS = 150
# Every iteration's event carries the whole loop state, and the broker refuses an event above its payload limit (1 MB in
# development) without an error the caller sees, so the run would wait forever. Condensing starts well below it.
STATE_BYTES = 600_000
EVENT_BYTES = 900_000
_CUT_FOR_THE_EVENT = "\n[…cut: the results together were too long. Ask for less at once to read the rest.]"
_DROPPED_RESULT = "agent.tool_loop.prompt.dropped_result"


class ToolLoopCondenser:
    """Fits a tool loop's conversation back into the prompt when it outgrew it, oldest material first.

    The model's thinking before the latest round goes first: it costs no summary, and the results keep the facts. If
    that is not enough, earlier tool results are condensed to what matters for the request, each keeping its place, so
    every tool call still has its answer. Then the conversation before the request becomes one summary; only then are
    the oldest results dropped. It also runs when the loop's state outgrows what one event can carry, which long reads
    reach before the prompt is full. The request is never touched, and the latest round only when it alone outgrows the
    prompt, since the model call would otherwise fail: its thinking goes before its results are cut, as an answer can
    do without the thinking but not without the results.
    """

    def __init__(
        self,
        llm: LLMConfig,
        budget: int,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None,
    ) -> None:
        self._llm = llm
        self._budget = budget
        self._displayer = displayer
        self._t = t
        self._user = user

    @staticmethod
    def outgrown(
        messages: list[Message], tools: list[ToolDefinition], budget: int, counter: Callable[[str], list[int]]
    ) -> bool:
        """The conversation and the offered tools' schemas no longer fit the prompt."""
        return ToolLoopCondenser.size(messages, tools, counter) > budget

    @staticmethod
    def oversized(state: ToolLoopState) -> bool:
        """The state no longer fits an event comfortably."""
        return ToolLoopCondenser._bytes(state) > STATE_BYTES

    @staticmethod
    def within_an_event(state: ToolLoopState) -> ToolLoopState:
        """The state is published before it can be condensed, so results too long for one event are cut first, the
        longest ones to the same length, and each says so. Where even that would not make it fit, they stay."""
        cut = state
        room = max((len(message.content) for message in state.messages if message.role == "tool"), default=0)
        while room and ToolLoopCondenser._bytes(cut) > EVENT_BYTES:
            room = room * 9 // 10
            messages = [
                message.model_copy(update={"contents": [TextContent(text=message.content[:room] + _CUT_FOR_THE_EVENT)]})
                if message.role == "tool" and len(message.content) > room + len(_CUT_FOR_THE_EVENT)
                else message
                for message in state.messages
            ]
            cut = state.model_copy(update={"messages": messages})
        return cut if ToolLoopCondenser._bytes(cut) <= EVENT_BYTES else state

    @staticmethod
    def _bytes(state: ToolLoopState) -> int:
        """As events serialize it, non-ASCII escaped."""
        return len(json.dumps(state.model_dump(mode="json")))

    @staticmethod
    def size(messages: list[Message], tools: list[ToolDefinition], counter: Callable[[str], list[int]]) -> int:
        prompt = [message.to_llama_index() for message in messages]
        thinking = [message.additional_kwargs.get("reasoning_content", "") for message in prompt]
        schemas = json.dumps([tool.to_openai() for tool in tools])
        return estimate_prompt_tokens(prompt, counter) + sum(len(counter(text)) for text in [*thinking, schemas])

    async def condense(self, state: ToolLoopState) -> ToolLoopState:
        """Condense until the prompt fits; when the tool schemas would leave the latest results no room, the model
        answers without tools, and a prompt that still does not fit is left to fail at the model gateway."""
        counter = self._llm.token_counter
        latest = self._latest_calls(state.messages)
        messages = self._without_thinking(state.messages[:latest]) + state.messages[latest:]
        thinned = state.model_copy(update={"messages": messages})
        fits = not self.outgrown(messages, state.tools, self._budget, counter) and not self.oversized(thinned)
        if messages != state.messages and fits:
            return await self._finished(state, messages, state.tools)
        request_at = self._last_request(messages)
        messages, results = await self._condense_results(messages, request_at)
        turns = 0
        if self.outgrown(messages, state.tools, self._budget, counter):
            messages, turns = await self._condense_turns(messages, request_at)
        if self.outgrown(messages, state.tools, self._budget, counter):
            messages = self._drop_oldest_results(messages, state.tools)
        if self.outgrown(messages, state.tools, self._budget, counter):
            messages = self._without_thinking(messages)
        tools = state.tools
        if self.outgrown(messages, tools, self._budget, counter):
            tools = self._tools_leaving_room(messages, tools)
            messages = self._cut_latest_results(messages, tools)
        if self.outgrown(messages, tools, self._budget, counter):
            tools = []
        messages = self._dropped_until_small(state.model_copy(update={"messages": messages, "tools": tools}))
        return await self._finished(state, messages, tools, results, turns)

    async def _finished(
        self,
        state: ToolLoopState,
        messages: list[Message],
        tools: list[ToolDefinition],
        results: int = 0,
        turns: int = 0,
    ) -> ToolLoopState:
        before = self.size(state.messages, state.tools, self._llm.token_counter)
        after = self.size(messages, tools, self._llm.token_counter)
        only_thinking = self._without_thinking(messages) == self._without_thinking(state.messages)
        status = "thinking_dropped" if only_thinking and tools == state.tools else "condensed"
        if after < before:
            await self._displayer.display_event(
                ToolLoopCondensedEvent(
                    loop=state.loop,
                    description=self._t(f"agent.tool_loop.status.{status}"),
                    tokens_before=before,
                    tokens_after=after,
                    condensed_results=results,
                    condensed_turns=turns,
                )
            )
        return state.model_copy(update={"messages": messages, "tools": tools, "needs_condensing": False})

    @staticmethod
    def _without_thinking(messages: list[Message]) -> list[Message]:
        return [message.model_copy(update={"reasoning_content": None}) for message in messages]

    async def _condense_results(self, messages: list[Message], request_at: int) -> tuple[list[Message], int]:
        """Every tool result older than the latest round and not condensed before, summarised for the request in its
        place; a summary is not summarised again, which would lose more each round for another task-model call."""
        earlier = [index for index in self._earlier_results(messages) if not self._already_condensed(messages[index])]
        if not earlier:
            return messages, 0
        request = messages[request_at].content if request_at >= 0 else ""
        summaries = await asyncio.gather(*(self._summarise_result(request, messages[index]) for index in earlier))
        condensed = list(messages)
        for index, summary in zip(earlier, summaries, strict=True):
            text = self._t("agent.tool_loop.prompt.condensed_result", summary=summary)
            condensed[index] = messages[index].model_copy(update={"contents": [TextContent(text=text)]})
        return condensed, len(earlier)

    async def _condense_turns(self, messages: list[Message], request_at: int) -> tuple[list[Message], int]:
        """The conversation between the leading instructions and the request, as one summary."""
        head = self._leading_system(messages)
        earlier = messages[head:request_at] if request_at > head else []
        if not earlier:
            return messages, 0
        transcript = "\n\n".join(f"{message.role}: {message.content}" for message in earlier)
        summary = await self._ask(self._t("agent.tool_loop.prompt.condense_turns", words=SUMMARY_WORDS * 2), transcript)
        # One system message: chat templates such as Qwen's reject any system message after the first.
        leading = [message.content for message in messages[:head]]
        system = Message.from_string(
            role="system",
            content="\n\n".join([*leading, self._t("agent.tool_loop.prompt.condensed_turns", summary=summary)]),
        )
        return [system, *messages[request_at:]], len(earlier)

    def _drop_oldest_results(self, messages: list[Message], tools: list[ToolDefinition]) -> list[Message]:
        """The last resort: earlier results give way, oldest first, until the rest fits."""
        dropped = list(messages)
        for index in self._earlier_results(messages):
            if not self.outgrown(dropped, tools, self._budget, self._llm.token_counter):
                break
            text = self._t(_DROPPED_RESULT)
            dropped[index] = messages[index].model_copy(update={"contents": [TextContent(text=text)]})
        return dropped

    def _dropped_until_small(self, state: ToolLoopState) -> list[Message]:
        """A state the prompt holds can still outgrow an event: earlier results give way, oldest first, until it
        fits."""
        messages = list(state.messages)
        for index in self._earlier_results(messages):
            if not self.oversized(state.model_copy(update={"messages": messages})):
                break
            text = self._t(_DROPPED_RESULT)
            messages[index] = messages[index].model_copy(update={"contents": [TextContent(text=text)]})
        return messages

    def _tools_leaving_room(self, messages: list[Message], tools: list[ToolDefinition]) -> list[ToolDefinition]:
        """The tools stay unless their schemas leave the latest results no room at all; a result cut to nothing to
        keep offering tools leaves the model nothing to answer from."""
        emptied = self._emptied(messages, self._latest_results(messages))
        return [] if self.outgrown(emptied, tools, self._budget, self._llm.token_counter) else tools

    def _cut_latest_results(self, messages: list[Message], tools: list[ToolDefinition]) -> list[Message]:
        """The latest results share what is left of the prompt, each cut to its part."""
        counter = self._llm.token_counter
        latest = self._latest_results(messages)
        if not latest:
            return messages
        note = self._t("agent.tool_loop.prompt.cut_result")
        emptied = self._emptied(messages, latest)
        room = max(self._budget - self.size(emptied, tools, counter), 0) // len(latest)
        cut = list(messages)
        for index in latest:
            content = messages[index].content
            if len(counter(content)) > room:
                cut[index] = messages[index].model_copy(
                    update={"contents": [TextContent(text=self._shortened(content, max(room, 0), counter) + note)]}
                )
        return cut

    def _emptied(self, messages: list[Message], latest: list[int]) -> list[Message]:
        note = self._t("agent.tool_loop.prompt.cut_result")
        return [
            message.model_copy(update={"contents": [TextContent(text=note)]}) if index in latest else message
            for index, message in enumerate(messages)
        ]

    @staticmethod
    def _shortened(content: str, room: int, counter: Callable[[str], list[int]]) -> str:
        """The longest start of `content` within `room` tokens, found by shrinking a character estimate."""
        text = content[: int(len(content) * room / max(len(counter(content)), 1))]
        while text and len(counter(text)) > room:
            text = text[: int(len(text) * 0.9)]
        return text

    def _already_condensed(self, result: Message) -> bool:
        """A result an earlier round condensed or dropped: summarising it again costs a model call and loses more."""
        condensed = self._t("agent.tool_loop.prompt.condensed_result", summary="")
        return result.content.startswith(condensed) or result.content == self._t(_DROPPED_RESULT)

    async def _summarise_result(self, request: str, result: Message) -> str:
        instruction = self._t("agent.tool_loop.prompt.condense_result", words=SUMMARY_WORDS)
        return await self._ask(instruction, f"{request}\n\n---\n\n{result.name}:\n{result.content}")

    async def _ask(self, instruction: str, material: str) -> str:
        messages = [
            ChatMessage(role=MessageRole.SYSTEM, content=instruction),
            ChatMessage(role=MessageRole.USER, content=material),
        ]
        async with self._llm.cost_reporting_llm(self._displayer, user=self._user) as llm:
            response = await llm.achat(messages)
        return (response.message.content or "").strip()

    @staticmethod
    def _earlier_results(messages: list[Message]) -> list[int]:
        """Tool results answering an assistant turn before the latest one with tool calls."""
        latest_calls = ToolLoopCondenser._latest_calls(messages)
        return [index for index, message in enumerate(messages[:latest_calls]) if message.role == "tool"]

    @staticmethod
    def _latest_calls(messages: list[Message]) -> int:
        return next((index for index in range(len(messages) - 1, -1, -1) if messages[index].tool_calls), len(messages))

    @staticmethod
    def _latest_results(messages: list[Message]) -> list[int]:
        earlier = ToolLoopCondenser._earlier_results(messages)
        return [index for index, message in enumerate(messages) if message.role == "tool" and index not in earlier]

    @staticmethod
    def _last_request(messages: list[Message]) -> int:
        return next((index for index in range(len(messages) - 1, -1, -1) if messages[index].role == "user"), -1)

    @staticmethod
    def _leading_system(messages: list[Message]) -> int:
        return next((index for index, message in enumerate(messages) if message.role != "system"), len(messages))
