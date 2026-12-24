from collections.abc import Sequence
from typing import Annotated, ClassVar

from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import (
    JiraPerson,
    JiraSearchSession,
    JiraTicketField,
    JiraTooManyTicketsError,
)

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_chosen_person import JiraChosenPerson, PersonField
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_name_search import JiraNameSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_nobody_matched_error import JiraNobodyMatchedError
from swiss_ai_hub.agent.agents.jira_agent.jira_person_labels import JiraPersonLabels


class JiraPeopleSearch:
    """Finds the people a name means among everyone there is in a selection. Jira itself answers a name it does not
    know with no tickets and no error."""

    MOST_NAMED: ClassVar[int] = 10

    @classmethod
    async def matching(
        cls,
        name: Annotated[str, "A name or a part of it"],
        field: Annotated[PersonField, "Whose people"],
        clauses: Annotated[Sequence[str], "The conditions of the selection"],
        session: Annotated[JiraSearchSession, "A signed-in session"],
        limit: Annotated[int, "The most tickets read when Jira cannot list the people"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> list[JiraChosenPerson]:
        """Never empty."""
        people = await session.people(clauses, field)
        listed = people is not None
        if people is None:
            people = await cls._people_of_tickets(field, clauses, session, limit, t)
        if not people:
            raise JiraNobodyMatchedError(
                f"No ticket of this selection has {'an assignee' if field == 'assignee' else 'a reporter'}, so nobody "
                f"named {name} either.",
                RefusalReason.NO_MATCHES,
            )
        labels = JiraPersonLabels.of(people)
        matched = [
            JiraChosenPerson(field=field, person=person, label=labels[person.id], in_query=listed)
            for person in people
            if person.matches(name)
        ]
        if not matched:
            some = ", ".join(sorted(labels.values())[: cls.MOST_NAMED])
            among = "among them" if len(people) > cls.MOST_NAMED else "namely"
            raise JiraNobodyMatchedError(
                f"Nobody named {name} is {field} of a ticket in this selection. This list is complete: {len(people)} "
                f"people, {among} {some}.",
                RefusalReason.UNKNOWN_VALUE,
                JiraNameSearch(argument=field, name=name, found=[]).nobody(t),
            )
        return sorted(matched, key=lambda chosen: chosen.label)

    @staticmethod
    async def _people_of_tickets(
        field: PersonField, clauses: Sequence[str], session: JiraSearchSession, limit: int, t: LocaleHandler
    ) -> list[JiraPerson]:
        try:
            tickets = await session.overviews(clauses, [JiraTicketField(field)], limit=limit)
        except JiraTooManyTicketsError as too_many:
            raise JiraCallRefusedError.from_reply(
                JiraErrorReply.from_error(too_many, t),
                f"The people of this selection could not be listed. Narrow it, or group by {field}.",
            ) from too_many
        people = [person for ticket in tickets if (person := getattr(ticket, field))]
        return list({person.id: person for person in people}.values())
