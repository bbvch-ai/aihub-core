from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace


class JiraSelectionHead:
    """What stands above every list and every count. Nothing has a default here, so that no caller can leave out a
    sentence without which the number is misread."""

    @classmethod
    def lines(
        cls,
        condition: Annotated[str, "The whole condition beside the arguments, typed JQL included"],
        profile_filter: Annotated[str, "The profile's fixed filter, empty without one"],
        request: Annotated[JiraCountRequest | None, "The groups or the share; None for a list"],
        change: Annotated[JiraChangeFilter | None, "The past change asked for"],
        terms: Annotated[Sequence[str], "The words looked for, empty without any"],
        place: Annotated[JiraTermPlace, "Where"],
        known: Annotated[JiraKnownValues, "The values Jira has"],
    ) -> list[str]:
        asked = [request.asked_status if request else None, change.asked_status if change else None]
        in_comments = bool(terms) and place is JiraTermPlace.COMMENTS
        found = [
            change.description(condition, known.statuses) if change else None,
            cls._hidden_by_the_profile(profile_filter, known) if change else None,
            JiraTermMatch.comment_note(terms) if in_comments else None,
            known.other_finished_statuses(condition, asked),
        ]
        return [line for line in found if line]

    @staticmethod
    def _hidden_by_the_profile(profile_filter: str, known: JiraKnownValues) -> str | None:
        """The filter looks at the status of today, a change at the past: a profile for finished tickets cannot see
        one that was closed and reopened."""
        if not JiraFieldName.selects_by_status(profile_filter):
            return None
        allowed = JiraCondition.read(profile_filter).statuses_allowed(known.statuses) or set()
        sides = {status.done for status in known.statuses if status.id in allowed and status.done is not None}
        if sides == {True}:
            hidden = "tickets that are open today, such as those closed and opened again,"
        elif sides == {False}:
            hidden = "tickets that are done today"
        else:
            hidden = "other tickets with such a change"
        return f"This profile only sees tickets that match its fixed filter today, so {hidden} can be missing."
