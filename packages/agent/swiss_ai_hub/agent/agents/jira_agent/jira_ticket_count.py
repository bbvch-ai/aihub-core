from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_done_count import JiraDoneCount
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_groups import JiraTicketGroups
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_shares import JiraTicketShares


class JiraTicketCount(BaseModel):
    """Every number an answer may need about one selection, worked out in code: the total, done and not done, then
    the groups or the share asked for. Never a single ticket."""

    NOTHING_MATCHES: ClassVar[str] = (
        "Total: 0 tickets. No ticket matches this selection. Check it against the question: a condition may be too "
        "narrow or wrong."
    )

    model_config = ConfigDict(frozen=True)

    tickets: Annotated[
        list[JiraTicketOverview], Field(description="The selected tickets, with the fields of the request loaded.")
    ]
    condition: Annotated[str, Field(description="The whole condition beside the arguments, typed JQL included.")] = ""
    request: Annotated[JiraCountRequest, Field(description="The groups or the share asked for.")] = JiraCountRequest()
    known: Annotated[JiraKnownValues, Field(description="The values Jira has.")] = JiraKnownValues()
    words: Annotated[
        JiraTermMatch | None, Field(description="The same tickets by the words looked for in title or description.")
    ] = None
    in_comments: Annotated[bool, Field(description="Whether Jira selected the tickets by words in comments.")] = False
    changed: Annotated[
        JiraChangedTickets | None, Field(description="How the tickets were selected by a past change.")
    ] = None

    @classmethod
    def nothing(cls, in_comments: Annotated[bool, "Whether words were looked for in comments"] = False) -> str:
        return JiraTermMatch.COMMENTS_FOUND_NONE if in_comments else cls.NOTHING_MATCHES

    @property
    def lines(self) -> list[str]:
        if self.changed is not None and self.changed.looked_at != 0:
            return [self.changed.summary(self.condition), *(self._about_changed if self.tickets else [])]
        if not self.tickets:
            return [self.nothing(self.in_comments)]
        total = f"Total: {JiraNumberText.tickets(len(self.tickets))}{' matching' if self.in_comments else ''}."
        done = JiraDoneCount.of(self.tickets, self.condition).line if self.words is None else None
        return [total, *([done] if done else []), *self._details]

    @property
    def _about_changed(self) -> list[str]:
        if self.words is None and not self.request.fields:
            return []
        number = len(self.tickets)
        these = "this 1 ticket" if number == 1 else f"these {number} tickets"
        return [f"Everything below is about {these}.", *self._details]

    @property
    def _details(self) -> list[str]:
        """With words, the groups and shares are about the tickets that have at least one of them."""
        if self.words is None:
            return self._numbers(self.tickets)
        found = self.words.with_words
        done = JiraDoneCount.of(found, self.condition).line
        lines = list(self.words.lines)
        if done:
            lines.append(
                f"{done} This counts only the tickets with at least one of the words, not the whole selection."
            )
        if self.request.fields:
            lines.append(
                f"The numbers below are about the {JiraNumberText.tickets(len(found))} with at least one of the words."
            )
        return [*lines, *(self._numbers(found) if found else [])]

    def _numbers(self, tickets: list[JiraTicketOverview]) -> list[str]:
        if self.request.share:
            return JiraTicketShares.lines(tickets, self.request, self.condition, self.known)
        if self.request.groups:
            return JiraTicketGroups.of(tickets, self.request, self.condition, self.known).lines
        return []
