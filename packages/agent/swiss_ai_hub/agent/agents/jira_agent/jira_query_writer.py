import logging
from collections.abc import Sequence
from datetime import date
from typing import Annotated, ClassVar

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from llama_index.core.llms import LLM
from llama_index.core.prompts import ChatPromptTemplate
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraInvalidQueryError, JiraSearchSession, JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.events.jira_query_written_event import JiraQueryWrittenEvent
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_query_prompt import JiraQueryPrompt
from swiss_ai_hub.agent.agents.jira_agent.jira_unknown_value import JiraUnknownValue
from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading
from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource

logger = logging.getLogger(__name__)

_KEY = "agent.jira_agent"


class JiraQueryWriter:
    """Turns a request into a JQL condition Jira accepts within the permitted projects and the fixed filter.

    The filter is checked first and alone, so a broken filter is the admin's to fix and never sent to the model. A
    condition the model wrote and Jira rejects goes back to the model with Jira's text, a bounded number of times;
    Jira's text never reaches the chat, as it can reveal values from any project the account sees. A condition the
    user wrote is run as written or refused. A version, project or ticket key the user named that does not exist ends
    the turn, with the versions or projects that do, since a correction could only swap or drop it.
    """

    KNOWN_VERSIONS_NAMED: ClassVar[int] = 10

    def __init__(
        self,
        session: Annotated[JiraSearchSession, "A signed-in session over the permitted projects"],
        config: Annotated[JiraAgentConfig, "The profile"],
        llm: Annotated[LLM, "The query model, its output capped"],
        displayer: Annotated[EventDisplayer, "Where the condition is shown as a thought"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ):
        self._session = session
        self._config = config
        self._llm = llm
        self._displayer = displayer
        self._t = t

    async def write(
        self,
        request: Annotated[str, "The user's message"],
        earlier: Annotated[Sequence[str], "The user's earlier requests, newest first"],
        today: Annotated[date, "Today's date, for relative dates"],
    ) -> JiraQueryWrittenEvent | JiraErrorReply:
        """Raises `JiraError` for what no correction can fix: the connection, the projects or the fixed filter."""
        await self._check_filter()
        versions = JiraQueryPrompt.newest_versions(await self._session.versions())
        messages = JiraQueryPrompt.messages(
            self._config.query_instructions,
            self._session.projects,
            versions,
            today,
            earlier,
            request,
            self._t,
        )
        attempts = self._config.max_query_attempts
        last_condition: str | None = None
        for attempt in range(1, attempts + 1):
            if attempt > 1:
                await self._displayer.display_thought(
                    self._t(f"{_KEY}.thoughts.correcting", attempt=attempt, attempts=attempts)
                )
            try:
                reading = await self._llm.astructured_predict(JqlReading, ChatPromptTemplate(messages))
            except ValueError as unreadable:
                logger.info("The query model's answer was unreadable (attempt %d): %s", attempt, unreadable)
                messages = [*messages, self._user(self._t(f"{_KEY}.prompt.correct_format"))]
                continue
            last_condition = reading.condition.strip()
            outcome = await self._checked(reading, attempt, [request, *earlier], versions)
            if not isinstance(outcome, str):
                return outcome
            messages = [*messages, *self._correction(reading, outcome)]
        return self._gave_up(last_condition, attempts)

    async def _check_filter(self) -> None:
        """The fixed filter alone, before any model call: a broken one is the admin's to fix, and no condition could
        repair it. Jira's verdict is kept by the session, so checking it again with each condition costs nothing."""
        if not self._config.mandatory_filter.strip():
            return
        try:
            await self._session.check([self._config.mandatory_filter])
        except JiraInvalidQueryError as invalid:
            if invalid.clause_index == 0:
                raise
            raise JiraInvalidQueryError(invalid.problems, clause_index=0) from invalid

    def _correction(self, reading: JqlReading, problems: str) -> list[ChatMessage]:
        """The model's own answer, then what to correct, so it sees exactly what was rejected."""
        return [
            ChatMessage(role=MessageRole.ASSISTANT, content=reading.model_dump_json()),
            self._user(
                JiraQueryPrompt.paragraphs(
                    self._t(f"{_KEY}.prompt.correct_query_problems", problems=problems),
                    self._t(f"{_KEY}.prompt.correct_query_rule"),
                )
            ),
        ]

    def _gave_up(self, last_condition: str | None, attempts: int) -> JiraErrorReply:
        """Names the last condition the model managed to write, even when a later answer was unreadable, so the user
        sees what was tried rather than "I could not understand"."""
        if last_condition is None:
            return JiraErrorReply.of("query_unreadable", RefusalReason.INVALID_QUERY, self._t)
        return JiraErrorReply.of(
            "query_attempts_exhausted",
            RefusalReason.INVALID_QUERY,
            self._t,
            detail=f"No condition Jira accepts after {attempts} attempts; the last was: {last_condition}",
            attempts=attempts,
            condition=last_condition,
        )

    async def _checked(
        self, reading: JqlReading, attempt: int, asked: list[str], versions: list[JiraVersion]
    ) -> JiraQueryWrittenEvent | JiraErrorReply | str:
        """The written condition, a reply ending the turn, or what the model is told to correct."""
        condition = reading.condition.strip()
        by_user = reading.source == JqlSource.USER
        if by_user and not self._verbatim(condition, asked[0]):
            return self._t(f"{_KEY}.prompt.not_verbatim")
        outside = JiraUnknownValue.outside_projects(condition, self._session.projects)
        missing = JiraUnknownValue.missing_versions(condition, versions)
        named = JiraUnknownValue.first_named([*outside, *missing], asked)
        if named is not None:
            return self._unknown(named, versions, f"The condition names {named.kind} {named.value}.")
        if outside:
            return self._t(f"{_KEY}.prompt.project_outside", projects=", ".join(self._session.projects))
        missing_tickets = await self._session.missing_tickets(JiraUnknownValue.named_tickets(condition, asked))
        if missing_tickets:
            ticket = JiraUnknownValue(kind="ticket", value=missing_tickets[0])
            return self._unknown(ticket, versions, f"Jira knows no ticket {ticket.value} the account may read.")
        try:
            await self._session.check([self._config.mandatory_filter, condition])
        except JiraInvalidQueryError as invalid:
            if invalid.clause_index == 0:
                raise
            return self._rejected(invalid, condition, by_user, asked, versions)
        await self._show(condition)
        return JiraQueryWrittenEvent(condition=condition, source=reading.source, attempts=attempt)

    def _rejected(
        self,
        invalid: JiraInvalidQueryError,
        condition: str,
        by_user: bool,
        asked: list[str],
        versions: list[JiraVersion],
    ) -> JiraErrorReply | str:
        detail = "; ".join(invalid.problems)
        unknown = JiraUnknownValue.in_problems(invalid.problems)
        if unknown is not None and unknown.named_in(asked):
            return self._unknown(unknown, versions, detail)
        if by_user:
            return JiraErrorReply.of(
                self._user_condition_key(invalid), RefusalReason.INVALID_QUERY, self._t, detail, condition=condition
            )
        if invalid.clause_index is None:
            logger.info("The condition is valid alone but not combined: %s", detail)
            return self._t(f"{_KEY}.prompt.combination_invalid")
        logger.info("Jira rejected the condition %r: %s", condition, detail)
        return "\n".join(invalid.problems)

    def _unknown(self, unknown: JiraUnknownValue, versions: list[JiraVersion], detail: str) -> JiraErrorReply:
        projects = ", ".join(self._session.projects)
        if unknown.kind == "ticket":
            return JiraErrorReply.of(
                "unknown_ticket",
                RefusalReason.UNKNOWN_VALUE,
                self._t,
                detail,
                requested=unknown.value,
                projects=projects,
            )
        if unknown.kind == "project":
            return JiraErrorReply.of(
                "unknown_project",
                RefusalReason.UNKNOWN_VALUE,
                self._t,
                detail,
                requested=unknown.value,
                projects=projects,
            )
        live = [version.name for version in versions if not version.archived]
        known = list(dict.fromkeys(live))[: self.KNOWN_VERSIONS_NAMED]
        if not known:
            return JiraErrorReply.of(
                "unknown_version_none",
                RefusalReason.UNKNOWN_VALUE,
                self._t,
                detail,
                requested=unknown.value,
                projects=projects,
            )
        return JiraErrorReply.of(
            "unknown_version",
            RefusalReason.UNKNOWN_VALUE,
            self._t,
            detail,
            requested=unknown.value,
            projects=projects,
            known=", ".join(known),
        )

    async def _show(self, condition: str) -> None:
        if condition:
            thought = self._t(f"{_KEY}.thoughts.condition", condition=condition)
        else:
            thought = self._t(f"{_KEY}.thoughts.condition_empty", projects=", ".join(self._session.projects))
        await self._displayer.display_thought(thought)

    @staticmethod
    def _user_condition_key(invalid: JiraInvalidQueryError) -> str:
        if any("ORDER BY" in problem for problem in invalid.problems):
            return "order_by_in_condition"
        return "invalid_condition" if invalid.clause_index == 1 else "invalid_combination"

    @staticmethod
    def _verbatim(condition: str, request: str) -> bool:
        return " ".join(condition.split()) in " ".join(request.split())

    @staticmethod
    def _user(content: str) -> ChatMessage:
        return ChatMessage(role=MessageRole.USER, content=content)
