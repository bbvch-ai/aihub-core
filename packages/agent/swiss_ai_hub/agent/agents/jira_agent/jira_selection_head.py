from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace


class JiraSelectionHead:
    """What stands above every list and every count. Nothing has a default here, so that no caller can leave out a
    sentence without which the number is misread."""

    @classmethod
    def lines(
        cls,
        condition: Annotated[str, "The whole condition beside the arguments, typed JQL included"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter"],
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
            profile.missing_beside_a_change if change else None,
            JiraTermMatch.comment_note(terms) if in_comments else None,
            known.other_finished_statuses(condition, asked, one_side=profile.side is not None),
        ]
        return [line for line in found if line]
