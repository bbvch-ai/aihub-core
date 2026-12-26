from typing import Annotated

from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import NoticeKind, NoticeSeverity
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_release_lines import JiraReleaseLines
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_reports import JiraSprintReports
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_outcomes import JiraToolOutcomes

_KEY = "agent.jira_agent.messages"


class JiraLoopNotices:
    """What code knows about a step-by-step answer and the model may not say: which tickets were left out, which lookup
    failed, how a condition ran. Shown beside the answer and kept on the stop event."""

    def __init__(
        self,
        question: Annotated[JiraLoopQuestion, "The user's words"],
        outcomes: Annotated[JiraToolOutcomes, "What the tool calls came to"],
        filtered: Annotated[bool, "Whether the profile has a fixed filter"],
        displayer: Annotated[EventDisplayer, "Where the notices are shown"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> None:
        self._question = question
        self._outcomes = outcomes
        self._filtered = filtered
        self._displayer = displayer
        self._t = t

    async def of_answer(self) -> list[str]:
        """For an answer from what the calls found."""
        return [
            *await self.of_queries(),
            *await self._show(NoticeKind.FIELDS_NOT_READ, self._left_out(), NoticeSeverity.WARNING),
        ]

    async def of_every_ending(self) -> list[str]:
        """What must stand beside an answer and a refusal alike, as the model tends to leave it out."""
        return [
            *await self._show(NoticeKind.QUERY_READING, self._names_nobody_has, NoticeSeverity.WARNING),
            *await self._show(NoticeKind.QUERY_READING, self._about_the_filter),
            *await self._show(NoticeKind.QUERY_READING, self._about_sprint_reports),
        ]

    @property
    def _about_sprint_reports(self) -> list[str]:
        """Whatever came of the calls: a model may have worked out a velocity from today's points."""
        asked = JiraSprintReports.are_asked_for(self._question.messages[0])
        return [self._t(f"{_KEY}.no_sprint_reports")] if asked else []

    @property
    def _names_nobody_has(self) -> list[str]:
        return [search.nobody(self._t) for search in self._outcomes.names_nobody_has]

    @property
    def _about_the_filter(self) -> list[str]:
        """The filter itself stays unsaid."""
        return [self._t(f"{_KEY}.sees_filtered")] if self._filtered and self._outcomes.selected_tickets else []

    async def of_queries(self) -> list[str]:
        """How the conditions read the request, which also explains a refusal."""
        sentences = []
        for note in self._outcomes.notes:
            sentences += await self._show(NoticeKind.QUERY_READING, [note.sentence(self._t)], note.severity)
        return sentences

    async def of_no_lookup(
        self,
        from_earlier: Annotated[bool, "Whether earlier results were at hand"],
        answer: Annotated[str, "What the user reads, empty if calls were refused"] = "",
    ) -> list[str]:
        """The list of releases in the prompt needs no tool: an answer that names one of them comes from there. That
        no ticket was read is left out where the notes of every ending say more."""
        source = "answered_from_earlier" if from_earlier else "no_ticket_read"
        if not from_earlier and JiraReleaseLines.names_one_of(answer, self._question.listed_releases):
            source = "answered_from_releases"
        says_more = source == "no_ticket_read" and bool(self._names_nobody_has)
        return [
            *await self._show(NoticeKind.FIELDS_NOT_READ, [] if says_more else [self._t(f"{_KEY}.{source}")]),
        ]

    def _left_out(self) -> list[str]:
        outcomes = self._outcomes
        sentences = []
        if outcomes.not_read:
            sentences.append(self._t(f"{_KEY}.tickets_not_read", keys=", ".join(outcomes.not_read)))
        if outcomes.not_shown_in_full:
            sentences.append(self._t(f"{_KEY}.tickets_not_in_full", keys=", ".join(outcomes.not_shown_in_full)))
        if outcomes.jira_failure:
            sentences.append(self._t(f"{_KEY}.lookup_failed", reason=outcomes.jira_failure.sentence).strip())
        if outcomes.was_too_large:
            sentences.append(self._t(f"{_KEY}.lookup_too_large", limit=JiraTicketSelection.MOST_TICKETS))
        if outcomes.in_comments:
            sentences.append(self._t(f"{_KEY}.words_in_comments"))
        return sentences

    async def _show(
        self, kind: NoticeKind, sentences: list[str], severity: NoticeSeverity = NoticeSeverity.INFO
    ) -> list[str]:
        for sentence in sentences:
            await self._displayer.display_notice(kind, sentence, severity=severity)
        return sentences
