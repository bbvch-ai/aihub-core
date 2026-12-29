from collections.abc import Sequence
from typing import Annotated, ClassVar

from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import (
    JiraCustomField,
    JiraInvalidQueryError,
    JiraJql,
    JiraSearchSession,
    JiraTicketField,
    JiraTicketOverview,
    JiraVersion,
)

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_name_search import JiraNameSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_own_tickets import JiraOwnTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_person_labels import JiraPersonLabels
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_query_writer import JiraQueryWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_release_lines import JiraReleaseLines
from swiss_ai_hub.agent.agents.jira_agent.jira_selected_group import JiraSelectedGroup
from swiss_ai_hub.agent.agents.jira_agent.jira_selected_tickets import JiraSelectedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_arguments import JiraSelectionArguments
from swiss_ai_hub.agent.agents.jira_agent.jira_short_answer import JiraShortAnswer
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_lines import JiraSprintLines
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_selection import JiraSprintSelection
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_call import JiraToolCall


class JiraTicketSelection:
    """From the arguments of a call to its tickets. The projects and the profile's filter are added by core and by
    this class to every search, so nothing a model or a user writes can reach beyond them."""

    MOST_TICKETS: ClassVar[int] = 2_000
    MOST_PEOPLE: ClassVar[int] = 50
    FILTERED: ClassVar[str] = (
        "This assistant only sees tickets that match: `{jql}`. Others are not counted, so 0 or 100 % can "
        "come from this filter alone. If a question is about tickets outside it, tell the user that it cannot be "
        "answered beyond this filter."
    )

    def __init__(
        self,
        call: Annotated[JiraToolCall, "What the call may use"],
        session: Annotated[JiraSearchSession, "A signed-in session over the permitted projects"],
        question: Annotated[JiraLoopQuestion, "The user's words"],
        arguments: Annotated[JiraSelectionArguments, "Which tickets"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
    ) -> None:
        self._call = call
        self._session = session
        self._question = question
        self._arguments = arguments
        self._extra = extra
        self._notes: list[JiraQueryNote] = []
        self._people_found: list[str] = []

    async def tickets(
        self,
        fields: Annotated[Sequence[JiraTicketField], "What the result shows or counts"],
        count: Annotated[JiraCountRequest | None, "The groups or the share; None for a list"] = None,
        ranked: Annotated[bool, "In backlog order"] = False,
        extra: Annotated[Sequence[JiraExtraField], "More the result shows or counts"] = (),
    ) -> JiraSelectedTickets:
        self._refuse_what_selects_nothing(count)
        await self._check_typed()
        written, versions = await self._written()
        condition = JiraCondition.joined(self._arguments.typed_jql, written)
        if count is not None:
            count.refuse_share_of_a_part(condition)
        known = await self._known(versions)
        sprints = self._sprints(condition)
        custom = self._to_load([*extra, *([sprints] if sprints else [])])
        groups = await self._groups(self._clauses(written), fields, known, ranked, custom)
        self._remember_who_changed(groups)
        releases = JiraReleaseLines.named_in(condition, versions, self._question.today)
        head = [
            *self._selected_by(condition),
            *self._about_sprints(sprints, groups, count),
            *self._head_lines,
            *releases,
            *self._people_found,
            *self._several_people(groups),
            *self._link_of_a_ticket(groups, count),
        ]
        return JiraSelectedTickets(
            condition=condition,
            head=head,
            groups=groups,
            known=known,
            record=self._record(groups, releases, self._sprints_by_id(condition, groups)),
            sprints=sprints,
        )

    async def _known(self, versions: Sequence[JiraVersion]) -> JiraKnownValues:
        return JiraKnownValues(
            issue_types={project.key: project.issue_types for project in self._session.project_details},
            versions=[version.name for version in versions],
            statuses=await self._session.statuses(),
        )

    @property
    def _head_lines(self) -> list[str]:
        """What a number is misread without."""
        arguments, shown_filter = self._arguments, self._call.config.shown_filter
        return [
            *([self.FILTERED.format(jql=shown_filter)] if shown_filter else []),
            *([arguments.change.description] if arguments.change else []),
            *([JiraTermMatch.comment_note(arguments.terms)] if arguments.in_comments else []),
        ]

    @property
    def _filter(self) -> str:
        return self._call.config.mandatory_filter

    def _sprints(self, condition: str) -> JiraSprintField | None:
        """Loaded whenever the condition or the filter asks for sprints: their dates and goals are part of the answer,
        and only they say which sprints were meant."""
        if self._extra.sprint is None:
            if any(clause.field == "sprint" for clause in JiraCondition.read(condition).clauses):
                self._extra.find("sprint")
            return None
        narrowed = self._extra.sprint.narrowed_by(condition, self._filter)
        return narrowed if narrowed.selection else None

    @staticmethod
    def _to_load(extra: Sequence[JiraExtraField]) -> list[JiraCustomField]:
        return list({field.id: field for asked in extra for field in asked.fields}.values())

    def _about_sprints(
        self, sprints: JiraSprintField | None, groups: Sequence[JiraSelectedGroup], count: JiraCountRequest | None
    ) -> list[str]:
        by_sprint = count is not None and count.by_sprint
        field = sprints or (self._extra.sprint if by_sprint else None)
        if field is None:
            return []
        return JiraSprintLines.head(field, [ticket for group in groups for ticket in group.tickets], by_sprint)

    def _refuse_what_selects_nothing(self, count: JiraCountRequest | None) -> None:
        if any(JiraOwnTickets.is_nobody(name) for name in self._arguments.people):
            sentence = self._call.t("agent.jira_agent.messages.own_name_needed")
            raise JiraCallRefusedError(
                f"Nothing was selected. Tell the user: {sentence}", RefusalReason.UNKNOWN_VALUE, sentence
            )
        if not self._arguments.request and not self._arguments.narrows:
            raise JiraCallRefusedError(
                "Nothing was selected: request is missing. Say in plain words which tickets, e.g. 'all tickets'."
            )
        if count is not None:
            change = self._arguments.change
            count.refuse_share_of_a_person_asked_for(
                self._arguments.assignee, self._arguments.reporter, change.person if change else None
            )

    async def _check_typed(self) -> None:
        """What is no copy may select other tickets than the user asked for. Everything else about it is left to
        Jira."""
        typed = self._arguments.typed_jql
        if not typed:
            return
        if not self._question.holds(typed):
            raise JiraCallRefusedError(
                "Nothing was selected: typed_jql stands in no message of the user like this. Copy it word for word, or "
                "leave typed_jql empty and describe the tickets in request."
            )
        JiraConditionCheck.refuse_own_account(typed, self._call.t("agent.jira_agent.messages.own_name_needed"))
        try:
            await self._session.check([self._filter, typed])
        except JiraInvalidQueryError as invalid:
            if invalid.clause_index != 1:
                raise
            raise JiraCallRefusedError(
                f"Nothing was selected: Jira does not accept this JQL. Tell the user. Jira said: {invalid} If the user "
                "wrote plain words, leave typed_jql empty and describe the tickets in request.",
                RefusalReason.INVALID_QUERY,
            ) from invalid

    async def _written(self) -> tuple[str, list[JiraVersion]]:
        """The condition for the words of the request, with the version list the writer read anyway."""
        if not self._arguments.request:
            return "", await self._session.versions()
        config = self._call.config
        async with config.llm.cost_reporting_llm(self._call.displayer, user=self._call.user) as llm:
            JiraShortAnswer.limit(llm)
            writer = JiraQueryWriter(self._session, config, llm, self._call.displayer, self._call.t, self._extra)
            written = await writer.write(
                self._arguments.request, [], self._question.today, user_words=self._question.messages
            )
        if isinstance(written, JiraErrorReply):
            raise JiraCallRefusedError.from_reply(written)
        self._notes = written.notes
        return written.condition, writer.versions

    def _clauses(self, written: str) -> list[str]:
        """The profile's filter first: by its place an error is known to be the administrator's to fix."""
        arguments = self._arguments
        comments = [JiraTermMatch.comment_clause(arguments.terms)] if arguments.in_comments else []
        period = arguments.change.date_clauses if arguments.change else []
        return [
            self._filter,
            *(text for text in (arguments.typed_jql, written) if text.strip()),
            *period,
            *comments,
        ]

    @property
    def _people_asked_for(self) -> dict[JiraTicketField, str]:
        named = {JiraTicketField.ASSIGNEE: self._arguments.assignee, JiraTicketField.REPORTER: self._arguments.reporter}
        return {field: name for field, name in named.items() if name}

    async def _person_clause(self, field: JiraTicketField, name: str) -> str:
        """By their ids: Jira answers a condition on a name it does not know with no ticket and no error. The ids go
        into the address of the search, which Jira refuses when it is too long: seen with 160 ids, and a question can
        name an assignee and a reporter."""
        people, cut_off = await self._session.people_named(name)
        more = " Jira's list was cut off, so people can be missing: ask for the full name." if cut_off else ""
        if not people:
            sentence = self._call.t("agent.jira_agent.messages.nobody_named", name=name)
            raise JiraCallRefusedError(
                f"Nothing was selected. Tell the user: {sentence}{more}", RefusalReason.UNKNOWN_VALUE, sentence
            )
        if len(people) > self.MOST_PEOPLE:
            sentence = self._call.t("agent.jira_agent.messages.name_too_common", limit=self.MOST_PEOPLE, name=name)
            raise JiraCallRefusedError(
                f"Nothing was selected. Tell the user: {sentence}", RefusalReason.INVALID_QUERY, sentence
            )
        if more:
            self._people_found.append(f"{field} {name}:{more}")
        return f"{field} in ({', '.join(JiraJql.string_literal(person.id) for person in people)})"

    async def _groups(
        self,
        clauses: Sequence[str],
        fields: Sequence[JiraTicketField],
        known: JiraKnownValues,
        ranked: bool,
        custom: Sequence[JiraCustomField],
    ) -> list[JiraSelectedGroup]:
        """One group for each person of a name asked for, with a past change also for each who made it."""
        change, asked = self._arguments.change, self._people_asked_for
        tickets = await self._session.overviews(
            [*clauses, *[await self._person_clause(field, name) for field, name in asked.items()]],
            list(dict.fromkeys([*fields, *asked, *([JiraTicketField.STATUS] if change else [])])),
            limit=self.MOST_TICKETS,
            changes=change.loads if change else None,
            ranked=ranked,
            custom_fields=custom,
        )
        apart = self._by_person(tickets)
        if change is None:
            return [JiraSelectedGroup(people=list(people), selected=own) for people, own in apart.items()]
        return [
            JiraSelectedGroup(
                people=[*people, *([f"changed by {changed.person}"] if changed.person else [])], selected=changed
            )
            for people, own in apart.items()
            for changed in change.applied_to(own, known)
        ]

    def _by_person(self, tickets: list[JiraTicketOverview]) -> dict[tuple[str, ...], list[JiraTicketOverview]]:
        """Two people can have one name, and their tickets must never be added up. Only people with such a ticket are
        named: Jira's search also knows those of other projects."""
        asked = self._people_asked_for
        labels = {field: JiraPersonLabels.of(getattr(ticket, field) for ticket in tickets) for field in asked}
        nobody = "no active account of this name has such a ticket"
        self._people_found += [
            f"{field} {name}: {', '.join(sorted(labels[field].values())) or nobody}." for field, name in asked.items()
        ]
        apart: dict[tuple[str, ...], list[JiraTicketOverview]] = {} if tickets else {(): []}
        for ticket in tickets:
            people = tuple(f"{field} {labels[field][getattr(ticket, field).id]}" for field in asked)
            apart.setdefault(people, []).append(ticket)
        return dict(sorted(apart.items()))

    def _remember_who_changed(self, groups: Sequence[JiraSelectedGroup]) -> None:
        change = self._arguments.change
        if change is None or change.person is None:
            return
        found = [changed.person for group in groups if isinstance(changed := group.selected, JiraChangedTickets)]
        self._call.names.append(JiraNameSearch(name=change.person, found=[name for name in found if name]))

    def _selected_by(self, condition: str) -> list[str]:
        notes = [note.sentence(self._call.t) for note in self._notes]
        return [
            f"Tickets selected by: {condition or '(every ticket)'}. Projects: {', '.join(self._session.projects)}.",
            *(f"Note: {note}" for note in dict.fromkeys(notes)),
        ]

    def _link_of_a_ticket(self, groups: Sequence[JiraSelectedGroup], count: JiraCountRequest | None) -> list[str]:
        """Rows per epic name tickets by their keys only; without the address the model makes one up."""
        site = self._session.site
        if site is None or count is None or JiraFieldName.EPIC not in count.fields:
            return []
        return [f"Link of a ticket: {site}/browse/<key>"] if any(group.number for group in groups) else []

    def _several_people(self, groups: Sequence[JiraSelectedGroup]) -> list[str]:
        if len(groups) < 2:
            return []
        return [f"{len(groups)} people have this name. Their tickets are given apart, without a total of both."]

    def _sprints_by_id(self, condition: str, groups: Sequence[JiraSelectedGroup]) -> dict[int, str]:
        """An id says nothing to a reader, so a wrong one would go unnoticed, and models leave the name out."""
        field = self._extra.sprint
        asked = JiraSprintSelection.of(condition, field) if field else None
        if not asked or not asked.ids:
            return {}
        there = field.among([ticket for group in groups for ticket in group.tickets])
        return {sprint.id: " ".join(sprint.name.split()) for sprint in there if sprint.id in asked.ids}

    def _record(
        self, groups: Sequence[JiraSelectedGroup], releases: Sequence[str], sprints_by_id: dict[int, str]
    ) -> JiraCallRecord:
        found = bool(releases) or any(group.number for group in groups)
        return JiraCallRecord(
            found=found,
            failure=None if found else RefusalReason.NO_MATCHES,
            notes=self._notes,
            sprints_by_id=sprints_by_id,
            in_comments=self._arguments.in_comments,
        )
