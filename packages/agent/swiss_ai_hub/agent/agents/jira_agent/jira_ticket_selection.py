from collections.abc import Sequence
from itertools import product
from typing import Annotated, ClassVar

from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import JiraCustomField, JiraCustomFieldKind, JiraSearchSession, JiraTicketField, JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_chosen_person import JiraChosenPerson, PersonField
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_empty_left_out import JiraEmptyLeftOut
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_lost_value_error import JiraLostValueError
from swiss_ai_hub.agent.agents.jira_agent.jira_name_search import JiraNameSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_nobody_matched_error import JiraNobodyMatchedError
from swiss_ai_hub.agent.agents.jira_agent.jira_own_tickets import JiraOwnTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_people_search import JiraPeopleSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter, JiraSide
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_query_writer import JiraQueryWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_refused_value import JiraRefusedValue
from swiss_ai_hub.agent.agents.jira_agent.jira_release_lines import JiraReleaseLines
from swiss_ai_hub.agent.agents.jira_agent.jira_selected_group import JiraSelectedGroup
from swiss_ai_hub.agent.agents.jira_agent.jira_selected_tickets import JiraSelectedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_arguments import JiraSelectionArguments
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_head import JiraSelectionHead
from swiss_ai_hub.agent.agents.jira_agent.jira_short_answer import JiraShortAnswer
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_lines import JiraSprintLines
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_names import JiraSprintNames
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_selection import JiraSprintSelection
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_call import JiraToolCall
from swiss_ai_hub.agent.agents.jira_agent.jira_user_jql import JiraUserJql
from swiss_ai_hub.agent.agents.jira_agent.jira_values_there import JiraValuesThere


class JiraTicketSelection:
    """From the arguments of a call to its tickets. The projects and the profile's filter are added by core and by
    this class to every search, so nothing a model or a user writes can reach beyond them."""

    MOST_TICKETS: ClassVar[int] = 2_000
    MOST_SPRINTS_NAMED: ClassVar[int] = 10

    def __init__(
        self,
        call: Annotated[JiraToolCall, "What the call may use"],
        session: Annotated[JiraSearchSession, "A signed-in session over the permitted projects"],
        question: Annotated[JiraLoopQuestion, "The user's words and typed JQL"],
        arguments: Annotated[JiraSelectionArguments, "Which tickets"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter"],
    ) -> None:
        self._call = call
        self._session = session
        self._question = question
        self._arguments = arguments
        self._extra = extra
        self._profile = profile
        self._typed: str | None = None
        self._typed_name: str | None = None
        self._notes: list[JiraQueryNote] = []
        self._for_the_model: list[str] = []
        self._told: list[str] = []
        self._sprints_meant: list[str] = []
        self._unseen: JiraSide | None = None

    async def tickets(
        self,
        fields: Annotated[Sequence[JiraTicketField], "What the result shows or counts"],
        count: Annotated[JiraCountRequest | None, "The groups or the share; None for a list"] = None,
        ranked: Annotated[bool, "In backlog order"] = False,
        extra: Annotated[Sequence[JiraExtraField], "More the result shows or counts"] = (),
    ) -> JiraSelectedTickets:
        self._refuse_what_selects_nothing(count)
        self._typed_name = self._question.typed.name_for(self._arguments.typed_jql, self._arguments.request)
        self._typed = self._question.typed.conditions[self._typed_name] if self._typed_name else None
        self._call.typed = self._typed_name
        written, versions = await self._written()
        if count is not None:
            count.refuse_share_of_a_part(JiraUserJql.narrowed(self._typed, written), self._profile)
        known = await self._known(versions)
        self._refuse_a_clash(written, known)
        self._refuse_a_side_never_seen(JiraUserJql.narrowed(self._typed, written), known)
        by_id = self._sprint_ids(JiraUserJql.narrowed(self._typed, written))
        written = await self._with_the_sprints_meant(written)
        condition = JiraUserJql.narrowed(self._typed, written)
        sprints = self._sprints(condition)
        needed = sprints or (self._extra.sprint if by_id or self._typed_sprints else None)
        custom = self._to_load([*extra, *([needed] if needed else [])])
        clauses = self._clauses(written)
        chosen = await self._chosen_people(clauses)
        groups = [
            group
            for people in product(*chosen.values())
            for group in await self._group(clauses, people, fields, known, ranked, custom)
        ]
        if self._unseen and not any(group.looked_at_any for group in groups):
            raise self._cannot_see(self._unseen)
        self._remember_who_changed(groups)
        self._note_sprints_by_id(by_id, groups)
        self._note_typed_sprints(groups)
        releases = JiraReleaseLines.named_in(condition, versions, self._question.today)
        head = [
            *self._selected_by(condition),
            *self._about_sprints(sprints, groups, count),
            *self._left_out(condition, count),
            *self._head_lines(condition, count, known),
            *releases,
            *(f"{asked}: {', '.join(person.label for person in found)}." for asked, found in chosen.items()),
            *self._several_people(groups),
            *self._typed_name_unknown(groups),
            *self._link_of_a_ticket(groups, count),
        ]
        return JiraSelectedTickets(
            condition=condition,
            head=head,
            groups=groups,
            known=known,
            record=self._record(groups, releases, count),
            sprints=sprints,
        )

    async def _known(self, versions: Sequence[JiraVersion]) -> JiraKnownValues:
        return JiraKnownValues(
            issue_types={project.key: project.issue_types for project in self._session.project_details},
            versions=[version.name for version in versions],
            statuses=await self._session.statuses(),
        )

    def _head_lines(self, condition: str, count: JiraCountRequest | None, known: JiraKnownValues) -> list[str]:
        arguments = self._arguments
        return JiraSelectionHead.lines(
            condition, self._profile, count, arguments.change, arguments.terms, arguments.place, known
        )

    def _sprints(self, condition: str) -> JiraSprintField | None:
        """Loaded whenever the condition or the filter asks for sprints: their dates and goals are part of the answer,
        and only they say which sprints were meant."""
        if self._extra.sprint is None:
            if any(clause.field == "sprint" for clause in JiraCondition.read(condition).clauses):
                self._extra.find("sprint")
            return None
        narrowed = self._extra.sprint.narrowed_by(condition, self._profile.text)
        return narrowed if narrowed.selection else None

    async def _with_the_sprints_meant(self, written: str) -> str:
        """Settled before the search, so that the list, every count and every exclusion are about the same sprints."""
        if self._extra.sprint is None:
            return written
        found = await JiraSprintNames.settled(
            written,
            self._question.messages,
            self._extra.sprint,
            self._profile.text,
            self._session,
            self.MOST_TICKETS,
            self._call.t,
        )
        self._sprints_meant = found.lines
        self._told += found.told
        return found.condition

    def _sprint_ids(self, condition: str) -> list[int]:
        """The sprints asked for by their id, before code writes ids of its own."""
        field = self._extra.sprint
        if field is None:
            return []
        asked = [
            int(value)
            for clause in JiraCondition.read(condition).clauses
            if field.is_named_by(clause) and not clause.excludes and not clause.about_the_past
            for value in clause.values
            if value.isdecimal()
        ]
        return list(dict.fromkeys(asked))

    def _note_sprints_by_id(self, ids: Sequence[int], groups: Sequence[JiraSelectedGroup]) -> None:
        """An id says nothing to a reader, so a wrong one would go unnoticed. The model reads the name anyway."""
        if not ids:
            return
        there = self._extra.sprint.among([ticket for group in groups for ticket in group.tickets])
        names = {sprint.id: " ".join(sprint.name.split()) for sprint in there}
        self._told += [
            self._call.t("agent.jira_agent.messages.sprint_by_id", id=sprint_id, sprint=names[sprint_id])
            for sprint_id in ids
            if sprint_id in names
        ]

    @property
    def _typed_sprints(self) -> list[str]:
        """The names of sprints the user typed as JQL, which Jira also finds as a part of another name."""
        field = self._extra.sprint
        if field is None or self._typed is None:
            return []
        return [
            value
            for clause in JiraCondition.read(self._typed).clauses
            if field.is_named_by(clause) and not clause.excludes and not clause.about_the_past
            for value in clause.values
            if not value.isdecimal()
        ]

    def _note_typed_sprints(self, groups: Sequence[JiraSelectedGroup]) -> None:
        """Typed JQL runs as typed, so the user must know which sprints it covers. Only those of the tickets found."""
        tickets = [ticket for group in groups for ticket in group.tickets]
        for name in dict.fromkeys(self._typed_sprints):
            text = JiraSprintSelection.one_spaced(name)
            there = [s for s in self._extra.sprint.among(tickets) if text in JiraSprintSelection.one_spaced(s.name)]
            if len(there) < 2 and all(JiraSprintSelection.one_spaced(sprint.name) == text for sprint in there):
                continue
            labels = list(self._extra.sprint.labels(there).values())
            more = f" (+{len(labels) - self.MOST_SPRINTS_NAMED})" if len(labels) > self.MOST_SPRINTS_NAMED else ""
            listed = f"{', '.join(labels[: self.MOST_SPRINTS_NAMED])}{more}"
            self._tell(
                "typed_sprints",
                f'{self._typed_name}: Jira finds a sprint by a part of its name, so "{name}" covers {listed}.',
                text=name,
                sprints=listed,
            )

    def _left_out(self, condition: str, count: JiraCountRequest | None) -> list[str]:
        empty = JiraEmptyLeftOut.line(condition, self._extra)
        by_sprint = count is not None and count.by_sprint
        others = by_sprint and any(
            self._extra.sprint.is_named_by(clause) and clause.leaves_out_values
            for clause in JiraCondition.read(condition).clauses
        )
        return [
            *([empty] if empty else []),
            *(["Tickets that were also in a sprint left out can be missing from every row."] if others else []),
        ]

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

    async def _written(self) -> tuple[str, list[JiraVersion]]:
        """The condition for the words of the request, with the version list the writer read anyway."""
        if self._typed is not None:
            for problem in JiraConditionCheck.notes_on_typed(
                self._typed, self._extra.people, self._call.t("agent.jira_agent.messages.own_name_needed")
            ):
                self._tell(f"typed_{problem.kind}", f"{self._typed_name}: {problem.note}")
        if not self._arguments.request:
            return "", await self._session.versions()
        config = self._call.config
        async with config.llm.cost_reporting_llm(self._call.displayer, user=self._call.user) as llm:
            JiraShortAnswer.limit(llm)
            writer = JiraQueryWriter(self._session, config, llm, self._call.displayer, self._call.t, self._extra)
            try:
                written = await writer.write(
                    self._arguments.request, [], self._question.today, user_words=self._question.messages
                )
            except JiraLostValueError as lost:
                raise await self._refusal_of(lost.refused) from lost
        self._extra.refuse_broken_in(written.condition)
        if isinstance(written, JiraErrorReply):
            raise JiraCallRefusedError.from_reply(written, self._with_the_values_there_are(written))
        self._notes = written.notes
        not_accepted = [JiraValuesThere.sentence_on(refused, self._extra, self._call.t) for refused in writer.replaced]
        self._for_the_model += not_accepted
        self._told += not_accepted
        return written.condition, writer.versions

    async def _refusal_of(self, refused: JiraRefusedValue) -> JiraCallRefusedError:
        """Where the field itself does not work, that says more."""
        for clause in refused.beside:
            self._extra.refuse_broken_in(clause.field)
        there = await JiraValuesThere.of(
            refused.clause, self._extra, self._profile.text, self._session, self.MOST_TICKETS
        )
        return there.refusal_of(refused, self._call.t)

    def _with_the_values_there_are(self, refusal: JiraErrorReply) -> str:
        """Jira refuses a sprint or a value it does not know, but does not list the ones it has."""
        tried = [
            field.name
            for field in self._extra.every
            if field.kind in (JiraCustomFieldKind.SPRINT, JiraCustomFieldKind.OPTION)
            and field.is_named_in(refusal.condition)
        ]
        advice = (
            f" To see the values of {tried[0]} there are, call count_tickets with group_by {tried[0]}." if tried else ""
        )
        return f"{refusal.message}{advice}"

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

    def _refuse_a_side_never_seen(self, condition: str, known: JiraKnownValues) -> None:
        """Before the people are searched for, or a person whose open tickets are hidden would be called unknown."""
        self._unseen = self._profile.unseen_side(condition, known.statuses)
        if self._unseen and self._profile.can_never_see(self._unseen):
            raise self._cannot_see(self._unseen)

    def _cannot_see(self, side: JiraSide) -> JiraCallRefusedError:
        self._call.unseen = side
        return JiraCallRefusedError(
            f"Nothing was selected: only {self._profile.side} tickets are visible to this profile, so whether there "
            f"are {side} ones cannot be told, and 0 would be wrong. Tell the user so.",
            RefusalReason.OUT_OF_SCOPE,
            self._profile.note_on_unseen(side, self._call.t),
        )

    def _tell(self, key: str, for_the_model: str, **values: str) -> None:
        """The same fact twice: in the result, and as a sentence the user reads whatever the model says."""
        self._for_the_model.append(for_the_model)
        self._told.append(self._call.t(f"agent.jira_agent.messages.{key}", name=f"[{self._typed_name}]", **values))

    def _clauses(self, written: str) -> list[str]:
        """The profile's filter first: by its place an error is known to be the administrator's to fix."""
        arguments = self._arguments
        comments = [JiraTermMatch.comment_clause(arguments.terms)] if arguments.in_comments else []
        period = arguments.change.date_clauses if arguments.change else []
        return [
            self._profile.text,
            *(text for text in (self._typed or "", written) if text.strip()),
            *period,
            *comments,
        ]

    async def _chosen_people(self, clauses: Sequence[str]) -> dict[str, list[JiraChosenPerson]]:
        """By what was asked for, e.g. `assignee Jan`."""
        named: dict[PersonField, str | None] = {
            "assignee": self._arguments.assignee,
            "reporter": self._arguments.reporter,
        }
        return {
            f"{field} {name}": await self._people_named(name, field, clauses) for field, name in named.items() if name
        }

    async def _people_named(self, name: str, field: PersonField, clauses: Sequence[str]) -> list[JiraChosenPerson]:
        try:
            found = await JiraPeopleSearch.matching(
                name, field, clauses, self._session, self.MOST_TICKETS, self._call.t
            )
        except JiraNobodyMatchedError as nobody:
            if self._unseen and nobody.reason is RefusalReason.NO_MATCHES:
                raise self._cannot_see(self._unseen) from nobody
            self._call.names.append(JiraNameSearch(argument=field, name=name, found=[]))
            raise
        self._call.names.append(JiraNameSearch(argument=field, name=name, found=[person.label for person in found]))
        return found

    async def _group(
        self,
        clauses: Sequence[str],
        people: Sequence[JiraChosenPerson],
        fields: Sequence[JiraTicketField],
        known: JiraKnownValues,
        ranked: bool,
        custom: Sequence[JiraCustomField],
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
            custom_fields=custom,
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

    def _remember_who_changed(self, groups: Sequence[JiraSelectedGroup]) -> None:
        change = self._arguments.change
        if change is None or change.person is None:
            return
        found = [changed.person for group in groups if isinstance(changed := group.selected, JiraChangedTickets)]
        self._call.names.append(
            JiraNameSearch(argument="changed_by", name=change.person, found=[name for name in found if name])
        )

    def _selected_by(self, condition: str) -> list[str]:
        notes = [*self._for_the_model, *(note.sentence(self._call.t) for note in self._notes)]
        return [
            f"Tickets selected by: {condition or '(every ticket)'}. Projects: {', '.join(self._session.projects)}.",
            *(f"Note: {note}" for note in dict.fromkeys(notes)),
            *self._sprints_meant,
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

    def _typed_name_unknown(self, groups: Sequence[JiraSelectedGroup]) -> list[str]:
        """Jira does not say that it knows no "Anna": the user is offered the search that does."""
        if self._typed is None or any(group.looked_at_any for group in groups):
            return []
        if not any(
            problem.kind == "person" for problem in JiraConditionCheck.problems(self._typed, self._extra.people)
        ):
            return []
        self._told.append(self._call.t("agent.jira_agent.messages.typed_name_unknown", name=f"[{self._typed_name}]"))
        return [f"Note: {JiraConditionCheck.SEARCH_BY_NAME}"]

    def _record(
        self, groups: Sequence[JiraSelectedGroup], releases: Sequence[str], count: JiraCountRequest | None
    ) -> JiraCallRecord:
        found = bool(releases) or any(group.number for group in groups)
        return JiraCallRecord(
            found=found,
            failure=None if found else RefusalReason.NO_MATCHES,
            notes=self._notes,
            told=list(dict.fromkeys(self._told)),
            in_comments=self._arguments.in_comments,
            counted_in_groups=bool(count and (count.fields or count.summed)),
        )
