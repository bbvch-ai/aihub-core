from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import LLMEvent, NoticeKind, NoticeSeverity
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import LENGTH_STOP
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_unread_fields import JiraUnreadFields

_KEY = "agent.jira_agent.messages"


class JiraNotices:
    """What the user must know about how an answer or a refusal came about, shown beside it rather than in it (ADR
    `2026_12_18_notices_shown_apart_from_the_answer`), and returned as sentences for the stop event, where a calling
    agent reads them. Each Jira step runs once per run, so no notice repeats."""

    @staticmethod
    async def answer(
        answer: Annotated[LLMEvent, "The streamed answer"],
        request: Annotated[str, "The user's message"],
        notes: Annotated[Sequence[JiraQueryNote], "How the query read the request"],
        displayer: Annotated[EventDisplayer, "Where the notices are shown"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
        json_answer: Annotated[bool, "Whether a caller asked for the answer as JSON"] = False,
    ) -> list[str]:
        """An answer the output limit cut short, then each note on the query, then fields the agent never reads. A
        JSON answer is never handed on cut short: the writer refuses one the limit cut off, passes on one that is
        whole and only padded up to the limit, and leaves one with no text to the schema correction."""
        sentences: list[str] = []
        if answer.finish_reason == LENGTH_STOP and not json_answer:
            message = t(f"{_KEY}.incomplete")
            hint = t(f"{_KEY}.incomplete_hint")
            await displayer.display_notice(
                NoticeKind.ANSWER_CUT_SHORT, message, severity=NoticeSeverity.WARNING, hint=hint
            )
            sentences.append(f"{message} {hint}")
        sentences.extend(await JiraNotices.query(notes, displayer, t))
        if JiraUnreadFields.asked_in(request):
            message = t(f"{_KEY}.unread_fields")
            await displayer.display_notice(NoticeKind.FIELDS_NOT_READ, message)
            sentences.append(message)
        return sentences

    @staticmethod
    async def query(
        notes: Annotated[Sequence[JiraQueryNote], "How the query read the request"],
        displayer: Annotated[EventDisplayer, "Where the notices are shown"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> list[str]:
        sentences = []
        for note in notes:
            sentence = note.sentence(t)
            await displayer.display_notice(NoticeKind.QUERY_READING, sentence, severity=note.severity)
            sentences.append(sentence)
        return sentences
