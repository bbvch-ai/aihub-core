from collections.abc import Sequence
from itertools import product
from typing import Annotated, ClassVar

from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import JiraSearchSession, JiraTicketField, JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_chosen_person import JiraChosenPerson, PersonField
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_own_tickets import JiraOwnTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_people_search import JiraPeopleSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_query_writer import JiraQueryWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_release_lines import JiraReleaseLines
from swiss_ai_hub.agent.agents.jira_agent.jira_selected_group import JiraSelectedGroup
from swiss_ai_hub.agent.agents.jira_agent.jira_selected_tickets import JiraSelectedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_arguments import JiraSelectionArguments
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_head import JiraSelectionHead
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_call import JiraToolCall
from swiss_ai_hub.agent.agents.jira_agent.jira_user_jql import JiraUserJql


class JiraTicketSelection:
    """From the arguments of a call to its tickets. The projects and the profile's filter are added by core and by
    this class to every search, so nothing a model or a user writes can reach beyond them."""

    MOST_TICKETS: ClassVar[int] = 2_000
    MOST_QUERY_TOKENS: ClassVar[int] = 1024

    def __init__(
        self,
        call: Annotated[JiraToolCall, "What the call may use"],
        session: Annotated[JiraSearchSession, "A signed-in session over the permitted projects"],
        question: Annotated[JiraLoopQuestion, "The user's words and typed JQL"],
        arguments: Annotated[JiraSelectionArguments, "Which tickets"],
    ) -> None:
        self._call = call
        self._session = session
        self._question = question
        self._arguments = arguments
        self._filter = call.config.mandatory_filter
        self._typed: str | None = None
        self._notes: list[JiraQueryNote] = []
        self._for_the_model: list[str] = []
        self._told: list[str] = []

    async def tickets(
        self,
        fields: Annotated[Sequence[JiraTicketField], "What the result shows or counts"],
        count: Annotated[JiraCountRequest | None, "The groups or the share; None for a list"] = None,
        ranked: Annotated[bool, "In backlog order"] = False,
    ) -> JiraSelectedTickets:
        self._refuse_what_selects_nothing()
        self._typed = self._question.typed.condition_for(self._arguments.typed_jql, self._arguments.request)
        self._call.typed = self._typed_name if self._typed is not None else None
        written, versions = await self._written()
        condition = JiraUserJql.narrowed(self._typed, written)
        if count is not None:
            count.refuse_share_of_a_part(condition, self._filter)
        known = JiraKnownValues(
            issue_types={project.key: project.issue_types for project in self._session.project_details},
            versions=[version.name for version in versions],
            statuses=await self._session.statuses(),
        )
        self._refuse_a_clash(written, known)
        clauses = self._clauses(written)
        chosen = await self._chosen_people(clauses)
        groups = [
            group
            for people in product(*chosen.values())
            for group in await self._group(clauses, people, fields, known, ranked)
        ]
        releases = JiraReleaseLines.named_in(condition, versions, self._question.today)
        head = [
            *self._selected_by(condition),
            *JiraSelectionHead.lines(
                condition,
                self._filter,
                count,
                self._arguments.change,
                self._arguments.terms,
                self._arguments.place,
                known,
            ),
            *releases,
            *(f"{asked}: {', '.join(person.label for person in found)}." for asked, found in chosen.items()),
            *self._several_people(groups),
            *self._typed_name_unknown(groups),
        ]
        return JiraSelectedTickets(
            condition=condition, head=head, groups=groups, known=known, record=self._record(groups, releases, count)
        )

    def _refuse_what_selects_nothing(self) -> None:
        if any(JiraOwnTickets.is_nobody(name) for name in self._arguments.people):
            sentence = self._call.t("agent.jira_agent.messages.own_name_needed")
            raise JiraCallRefusedError(
                f"Nothing was selected. Tell the user: {sentence}", RefusalReason.UNKNOWN_VALUE, sentence
            )
        if not self._arguments.request and not self._arguments.narrows:
            raise JiraCallRefusedError(
                "Nothing was selected: request is missing. Say in plain words which tickets, e.g. 'all tickets'."
            )

    async def _written(self) -> tuple[str, list[JiraVersion]]:
        """The condition for the words of the request, with the version list the writer read anyway."""
        if self._typed is not None:
            for problem in JiraConditionCheck.notes_on_typed(self._typed):
                self._tell(f"typed_{problem.kind}", f"{self._typed_name}: {problem.note}")
        if not self._arguments.request:
            return "", await self._session.versions()
        config = self._call.config
        async with config.llm.cost_reporting_llm(self._call.displayer, user=self._call.user) as llm:
            llm.max_tokens = self.MOST_QUERY_TOKENS
            writer = JiraQueryWriter(self._session, config, llm, self._call.displayer, self._call.t)
            written = await writer.write(
                self._arguments.request, [], self._question.today, user_words=self._question.messages
            )
        if isinstance(written, JiraErrorReply):
            raise JiraCallRefusedError(written.message, written.reason, written.message)
        self._notes = written.notes
        return written.condition, writer.versions

    @property
    def _typed_name(self) -> str:
        return next(name for name, text in self._question.typed.conditions.items() if text == self._typed)

    def _refuse_a_clash(self, written: str, known: JiraKnownValues) -> None:
        """A model can ask again without the status; the user's own condition runs as typed, with a note."""
        change = self._arguments.change
        if change is None:
            return
        if change.clashes_with(written, known.statuses):
            raise JiraCallRefusedError(
                "Nothing was selected: a status in the request means the status of today, so tickets changed back "
                "later would be lost. Call again without the status in the request; the result says how many are done "
                "today."
            )
        if self._typed is not None and change.clashes_with(self._typed, known.statuses):
            self._tell(
                "typed_status_of_today",
                f"{self._typed_name} selects by the status of today, so tickets changed back later are missing.",
            )

    def _tell(self, key: str, for_the_model: str) -> None:
        """The same fact twice: in the result, and as a sentence the user reads whatever the model says."""
        self._for_the_model.append(for_the_model)
        self._told.append(self._call.t(f"agent.jira_agent.messages.{key}", name=f"[{self._typed_name}]"))

    def _clauses(self, written: str) -> list[str]:
        """The profile's filter first: by its place an error is known to be the administrator's to fix."""
        arguments = self._arguments
        comments = [JiraTermMatch.comment_clause(arguments.terms)] if arguments.in_comments else []
        period = arguments.change.date_clauses if arguments.change else []
        return [self._filter, *(text for text in (self._typed or "", written) if text.strip()), *period, *comments]

    async def _chosen_people(self, clauses: Sequence[str]) -> dict[str, list[JiraChosenPerson]]:
        """By what was asked for, e.g. `assignee Jan`."""
        named: dict[PersonField, str | None] = {
            "assignee": self._arguments.assignee,
            "reporter": self._arguments.reporter,
        }
        return {
            f"{field} {name}": await JiraPeopleSearch.matching(
                name, field, clauses, self._session, self.MOST_TICKETS, self._call.t
            )
            for field, name in named.items()
            if name
        }

    async def _group(
        self,
        clauses: Sequence[str],
        people: Sequence[JiraChosenPerson],
        fields: Sequence[JiraTicketField],
        known: JiraKnownValues,
        ranked: bool,
    ) -> list[JiraSelectedGroup]:
        """One group, or with a past change one for each person of the name asked for."""
        change = self._arguments.change
        needed = [*fields, *(JiraTicketField(person.field) for person in people)]
        tickets = await self._session.overviews(
            [*clauses, *(person.clause for person in people)],
            list(dict.fromkeys([*needed, *([JiraTicketField.STATUS] if change else [])])),
            limit=self.MOST_TICKETS,
            changes=change.loads if change else None,
            ranked=ranked,
        )
        for person in people:
            tickets = person.tickets_among(tickets)
        titles = [person.title for person in people]
        if change is None:
            return [JiraSelectedGroup(people=titles, selected=tickets)]
        return [
            JiraSelectedGroup(
                people=[*titles, *([f"changed by {changed.person}"] if changed.person else [])], selected=changed
            )
            for changed in change.applied_to(tickets, known)
        ]

    def _selected_by(self, condition: str) -> list[str]:
        notes = [*self._for_the_model, *(note.sentence(self._call.t) for note in self._notes)]
        return [
            f"Tickets selected by: {condition or '(every ticket)'}. Projects: {', '.join(self._session.projects)}.",
            *(f"Note: {note}" for note in dict.fromkeys(notes)),
        ]

    def _several_people(self, groups: Sequence[JiraSelectedGroup]) -> list[str]:
        if len(groups) < 2:
            return []
        return [f"{len(groups)} people have this name. Their tickets are given apart, without a total of both."]

    def _typed_name_unknown(self, groups: Sequence[JiraSelectedGroup]) -> list[str]:
        """Jira does not say that it knows no "Anna": the user is offered the search that does."""
        if self._typed is None or any(group.looked_at_any for group in groups):
            return []
        if not any(problem.kind == "person" for problem in JiraConditionCheck.problems(self._typed)):
            return []
        self._told.append(self._call.t("agent.jira_agent.messages.typed_name_unknown", name=f"[{self._typed_name}]"))
        return [f"Note: {JiraConditionCheck.SEARCH_BY_NAME}"]

    def _record(
        self, groups: Sequence[JiraSelectedGroup], releases: Sequence[str], count: JiraCountRequest | None
    ) -> JiraCallRecord:
        found = bool(releases) or any(group.number for group in groups)
        nobody = not found and any(group.nobody_matched for group in groups)
        person = self._arguments.change.person if self._arguments.change else None
        return JiraCallRecord(
            found=found,
            failure=None if found else RefusalReason.UNKNOWN_VALUE if nobody else RefusalReason.NO_MATCHES,
            sentence=self._call.t("agent.jira_agent.messages.person_not_found", name=person) if nobody else "",
            notes=self._notes,
            told=list(dict.fromkeys(self._told)),
            in_comments=self._arguments.in_comments,
            counted_in_groups=bool(count and count.fields),
        )
