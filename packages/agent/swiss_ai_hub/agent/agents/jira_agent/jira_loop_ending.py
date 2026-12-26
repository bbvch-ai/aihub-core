import logging
from collections.abc import Sequence
from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    LLMEvent,
    Message,
    NoticeKind,
    NoticeSeverity,
    RefusalReason,
    RefusalStopEvent,
    ResponseSchema,
    ToolLoopFinishedEvent,
    ToolLoopIterationEvent,
    ToolResultEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_reply import JiraAgentReply
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_numbers import JiraAnswerNumbers
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import LENGTH_STOP, JiraAnswerWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_empty_answer_error import JiraEmptyAnswerError
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_notices import JiraLoopNotices
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_outcomes import JiraToolOutcomes
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation

logger = logging.getLogger(__name__)
_KEY = "agent.jira_agent.messages"


class JiraLoopEnding:
    """Ends a step-by-step turn. What the tool calls came to decides between an answer and a refusal, not the model's
    words: a calling agent must be able to tell "no ticket matches" from an answer."""

    def __init__(
        self,
        config: Annotated[JiraAgentConfig, "The run's profile"],
        question: Annotated[JiraLoopQuestion, "The user's words and typed JQL"],
        outcomes: Annotated[JiraToolOutcomes, "What the tool calls came to"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter"],
        displayer: Annotated[EventDisplayer, "Where sentences and notices are shown"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> None:
        self._config = config
        self._question = question
        self._outcomes = outcomes
        self._displayer = displayer
        self._t = t
        self._notices = JiraLoopNotices(question, outcomes, profile, displayer, t)

    async def end(
        self,
        finished: Annotated[ToolLoopFinishedEvent, "The loop's end, with the streamed answer"],
        history: Annotated[list[ChatMessage], "The conversation as the user sees it"],
        response_schema: Annotated[ResponseSchema | None, "The JSON shape a caller asked for, if any"],
        restored: Annotated[bool, "Whether results of earlier turns were at hand"],
    ) -> Conversation.CompleteRequest:
        """The answer goes on with the conversation the user wrote, not with the one the model saw. After refused calls
        up to the limit a model may make up tickets, so the user is told that nothing was read."""
        conversation = [Message.from_llama_index(message) for message in history]
        answer = finished.answer.model_copy(update={"input_messages": conversation})
        failure = self._outcomes.failure
        if failure and not (failure.failure is RefusalReason.NO_MATCHES and response_schema is not None):
            sentence = failure.sentence or self._general_sentence(failure.failure)
            always_said = failure.always_said or finished.stopped_early
            return await self._refused(answer, failure.failure, sentence, always_said, restored)
        if refusal := self._cut_short(answer, response_schema):
            return await self._refused(answer, refusal.reason, refusal.message, True, restored)
        if self._outcomes.records:
            notes = await self._notices.of_answer()
        else:
            notes = await self._notices.of_no_lookup(restored, self._text_of(answer))
        notes += await self._notices.of_every_ending()
        return JiraAgentReply.answered(answer, [*await self._ended_early(finished, response_schema), *notes])

    def log_numbers_without_source(
        self,
        answer: Annotated[str, "The answer the user reads"],
        results: Annotated[Sequence[ToolResultEvent], "Every tool result of the run"],
        first: Annotated[ToolLoopIterationEvent | None, "The start of the loop, with the prompt and earlier results"],
    ) -> None:
        """For the log only: it cannot tell a number the model worked out rightly from a wrong one."""
        before = first.state.messages if first else []
        findings = JiraAnswerNumbers.without_source(
            answer,
            [
                *(message.content or "" for message in before if message.role != "assistant"),
                *(r.content for r in results),
            ],
            self._question.versions,
            self._question.today,
            self._outcomes.counted_in_groups,
        )
        if findings:
            logger.warning("The answer has numbers that no tool result has: %s", ", ".join(findings))

    def _cut_short(self, answer: LLMEvent, response_schema: ResponseSchema | None) -> JiraErrorReply | None:
        """As for an answer from all tickets (`JiraAnswerWriter.stream`): nothing to read is no answer, and JSON the
        output limit cut off may lack tickets without a sign of it."""
        text = self._text_of(answer)
        cut_short = answer.finish_reason == LENGTH_STOP
        if not text.strip():
            if not cut_short:
                raise JiraEmptyAnswerError(
                    f"{self._config.llm.model_name} stopped ({answer.finish_reason}) without text."
                )
            if response_schema is None:
                return JiraErrorReply.of("answer_cut_short_empty", RefusalReason.SELECTION_TOO_LARGE, self._t)
            return None
        if response_schema is not None and cut_short and not JiraAnswerWriter.matches(response_schema, text):
            return JiraErrorReply.of("json_cut_short", RefusalReason.SELECTION_TOO_LARGE, self._t)
        return None

    async def _refused(
        self, answer: LLMEvent, reason: RefusalReason, sentence: str, always_said: bool, restored: bool
    ) -> Conversation.CompleteRequest:
        """What was streamed stays, since the user has read it. A fixed sentence follows only where the model's own
        words do not say it best (`JiraCallRecord.always_said`), or where there are none. Words that stand alone after
        refused calls get the notice that nothing was read for them, as they may be from what was read earlier."""
        text = self._text_of(answer).strip()
        stands_alone = bool(text) and not always_said
        if not stands_alone:
            added = f"\n\n{sentence}" if text else sentence
            await self._displayer.display_chunk(added, model_name=answer.chat_model_name)
            text += added
        if reason in JiraErrorReply.NOTED_REASONS:
            notes = await self._notices.of_queries()
        else:
            notes = await self._notices.of_no_lookup(restored) if stands_alone else []
        notes += await self._notices.of_every_ending(said="" if stands_alone else sentence)
        output = [Message.from_string(role="assistant", content=text, name=answer.chat_model_name)]
        stop = RefusalStopEvent(
            reason=reason, output_messages=output, chat_model_name=answer.chat_model_name, notes=notes
        )
        return Conversation.complete(answer=answer.model_copy(update={"output_messages": output}), stop=stop)

    def _general_sentence(self, reason: RefusalReason) -> str:
        if reason is RefusalReason.NO_MATCHES:
            return JiraErrorReply.no_matches(self._config.mandatory_filter, self._config.projects(), self._t).message
        return self._t(f"{_KEY}.not_looked_up")

    async def _ended_early(self, finished: ToolLoopFinishedEvent, response_schema: ResponseSchema | None) -> list[str]:
        """The loop shows its own limit itself; a calling agent reads it here."""
        sentences = [self._t("agent.tool_loop.notice.stopped_early")] if finished.stopped_early else []
        if finished.answer.finish_reason == LENGTH_STOP and response_schema is None:
            message, hint = self._t(f"{_KEY}.incomplete"), self._t(f"{_KEY}.incomplete_hint")
            await self._displayer.display_notice(
                NoticeKind.ANSWER_CUT_SHORT, message, severity=NoticeSeverity.WARNING, hint=hint
            )
            sentences.append(f"{message} {hint}")
        return sentences

    @staticmethod
    def _text_of(answer: LLMEvent) -> str:
        return (answer.output_messages[-1].content if answer.output_messages else "") or ""
