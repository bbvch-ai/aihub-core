from typing import Annotated

from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import NoticeKind, NoticeSeverity
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_release_lines import JiraReleaseLines
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_reports import JiraSprintReports
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_outcomes import JiraToolOutcomes

_KEY = "agent.jira_agent.messages"


class JiraLoopNotices:
    """What code knows about a step-by-step answer and the model may not say: which tickets were left out, which lookup
    failed, how a condition ran. Shown beside the answer and kept on the stop event, with typed JQL as it was typed."""

    def __init__(
        self,
        question: Annotated[JiraLoopQuestion, "The user's words and typed JQL"],
        outcomes: Annotated[JiraToolOutcomes, "What the tool calls came to"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter"],
        displayer: Annotated[EventDisplayer, "Where the notices are shown"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> None:
        self._question = question
        self._outcomes = outcomes
        self._profile = profile
        self._displayer = displayer
        self._t = t

    async def of_answer(self) -> list[str]:
        """For an answer from what the calls found."""
        return [
            *await self.of_queries(),
            *await self._show(NoticeKind.FIELDS_NOT_READ, self._left_out(), NoticeSeverity.WARNING),
        ]

    async def of_every_ending(
        self, said: Annotated[str, "A fixed sentence the user reads already, empty without one"] = ""
    ) -> list[str]:
        """What must stand beside an answer and a refusal alike, as the model tends to leave it out."""
        nobody = [note for note in self._names_nobody_has if note != said]
        return [
            *await self._show(NoticeKind.QUERY_READING, nobody, NoticeSeverity.WARNING),
            *await self._show(NoticeKind.QUERY_READING, [note for note in self._what_the_profile_sees if note != said]),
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
    def _what_the_profile_sees(self) -> list[str]:
        """That a side cannot be seen says more than which one is seen."""
        if self._outcomes.unseen:
            return [self._profile.note_on_unseen(side, self._t) for side in self._outcomes.unseen]
        note = self._profile.note(self._t) if self._outcomes.selected_tickets else None
        return [note] if note else []

    async def of_queries(self) -> list[str]:
        """How the conditions read the request, which also explains a refusal."""
        sentences = []
        for note in self._outcomes.notes:
            sentences += await self._show(NoticeKind.QUERY_READING, [note.sentence(self._t)], note.severity)
        return [*sentences, *await self._show(NoticeKind.QUERY_READING, self._about_typed_jql())]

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
        says_more = source == "no_ticket_read" and bool(self._names_nobody_has or self._what_the_profile_sees)
        return [
            *await self._show(NoticeKind.QUERY_READING, self._about_typed_jql()),
            *await self._show(NoticeKind.FIELDS_NOT_READ, [] if says_more else [self._t(f"{_KEY}.{source}")]),
        ]

    def _about_typed_jql(self) -> list[str]:
        typed = self._question.typed
        unused = typed.unused(self._outcomes.typed)
        return [
            *(self._t(f"{_KEY}.typed_not_accepted", condition=condition) for condition in typed.not_accepted),
            *(self._t(f"{_KEY}.typed_unused", name=f"[{name}]") for name in unused),
            *(self._t(f"{_KEY}.typed_sorted", name=f"[{name}]") for name in typed.sorted_by_user if name not in unused),
            *self._outcomes.told,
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
        shown = [self._question.typed.put_back(sentence) for sentence in sentences]
        for sentence in shown:
            await self._displayer.display_notice(kind, sentence, severity=severity)
        return shown
