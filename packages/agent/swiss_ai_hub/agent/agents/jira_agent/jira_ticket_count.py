from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_done_count import JiraDoneCount
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_lines import JiraSprintLines
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_groups import JiraTicketGroups
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_shares import JiraTicketShares
from swiss_ai_hub.agent.agents.jira_agent.jira_value_sums import JiraValueSums


class JiraTicketCount(BaseModel):
    """Every number an answer may need about one selection, worked out in code: the total, done and not done, then
    the groups or the share asked for. Never a single ticket."""

    NOTHING_MATCHES: ClassVar[str] = (
        "No ticket matches this selection. Check it against the question: a condition may be too narrow or wrong."
    )

    model_config = ConfigDict(frozen=True)

    selected: Annotated[
        list[JiraTicketOverview] | JiraChangedTickets,
        Field(description="The tickets with the fields of the request loaded, or those of them with a past change."),
    ]
    condition: Annotated[str, Field(description="The whole condition beside the arguments, typed JQL included.")]
    profile: Annotated[JiraProfileFilter, Field(description="The profile's fixed filter, no part of the condition.")]
    request: Annotated[JiraCountRequest, Field(description="The groups or the share asked for.")]
    terms: Annotated[list[str], Field(description="The words looked for, empty without any.")]
    place: Annotated[JiraTermPlace, Field(description="Where the words were looked for.")]
    known: Annotated[JiraKnownValues, Field(description="The values Jira has.")]
    sprints: Annotated[
        JiraSprintField | None, Field(description="The sprints the condition asks for; None if it asks for none.")
    ] = None

    @classmethod
    def nothing(
        cls,
        in_comments: Annotated[bool, "Whether words were looked for in comments"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter"],
    ) -> str:
        why = JiraTermMatch.COMMENTS_FOUND_NONE if in_comments else cls.NOTHING_MATCHES
        return f"Total: 0 tickets{profile.among_the_visible}. {why}"

    @property
    def lines(self) -> list[str]:
        if isinstance(self.selected, JiraChangedTickets) and self.selected.looked_at != 0:
            return [
                self.selected.summary(self.condition, self.profile),
                *(self._about_changed if self._tickets else []),
            ]
        if not self._tickets:
            return [self.nothing(self._in_comments, self.profile)]
        total = f"Total: {JiraNumberText.tickets(len(self._tickets))}{' matching' if self._in_comments else ''}."
        done = None if self._words_in_texts else JiraDoneCount.of(self._tickets, self.condition, self.profile).line
        return [total, *([done] if done else []), *self._details]

    @property
    def _tickets(self) -> list[JiraTicketOverview]:
        return self.selected.tickets if isinstance(self.selected, JiraChangedTickets) else self.selected

    @property
    def _in_comments(self) -> bool:
        """Jira has then selected the tickets by the words."""
        return bool(self.terms) and self.place is JiraTermPlace.COMMENTS

    @property
    def _words_in_texts(self) -> bool:
        return bool(self.terms) and not self._in_comments

    @property
    def _about_changed(self) -> list[str]:
        if not self._words_in_texts and not self._asks_more:
            return []
        number = len(self._tickets)
        these = "this 1 ticket" if number == 1 else f"these {number} tickets"
        return [f"Everything below is about {these}.", *self._details]

    @property
    def _details(self) -> list[str]:
        """With words, the groups and shares are about the tickets that have at least one of them."""
        if not self._words_in_texts:
            return self._numbers(self._tickets)
        words = JiraTermMatch.of(self._tickets, self.terms, self.place)
        found = words.with_words
        done = JiraDoneCount.of(found, self.condition, self.profile).line
        lines = words.lines
        if done:
            only = "This counts only the tickets with at least one of the words, not the whole selection."
            lines.append(done if self.profile.side else f"{done} {only}")
        if self._asks_more:
            lines.append(
                f"The numbers below are about the {JiraNumberText.tickets(len(found))} with at least one of the words."
            )
        return [*lines, *(self._numbers(found) if found else [])]

    @property
    def _asks_more(self) -> bool:
        return bool(self.request.fields or self.request.summed)

    def _numbers(self, tickets: list[JiraTicketOverview]) -> list[str]:
        """Over several running sprints also for each of them, the points as well."""
        request, several = self.request, []
        if not request.by_sprint:
            several = JiraSprintLines.of_each(self.sprints, tickets, self.condition, self.profile)
        if several and not request.fields:
            request = request.model_copy(update={"groups": [self.sprints]})
        if request.leave_out and not request.groups:
            several.append("Nothing was left out: leave_out is only for the values of a group_by field.")
        if request.summed:
            return [*several, *self._sums(tickets, request)]
        return [*several, *self._groups_or_share(tickets)]

    def _sums(self, tickets: list[JiraTicketOverview], request: JiraCountRequest) -> list[str]:
        return JiraValueSums(
            tickets=tickets,
            request=request,
            condition=self.condition,
            profile=self.profile,
            known=self.known,
        ).lines

    def _groups_or_share(self, tickets: list[JiraTicketOverview]) -> list[str]:
        if self.request.share:
            return JiraTicketShares.lines(tickets, self.request, self.condition, self.profile, self.known)
        if self.request.groups:
            return JiraTicketGroups.of(tickets, self.request, self.condition, self.profile, self.known).lines
        return []
