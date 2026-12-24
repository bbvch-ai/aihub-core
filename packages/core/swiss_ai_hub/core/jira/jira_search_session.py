import asyncio
from collections.abc import Collection, Sequence
from functools import cached_property
from typing import Annotated, Any, ClassVar, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from swiss_ai_hub.core.jira.jira_client import JiraClient
from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_custom_field import JiraCustomField
from swiss_ai_hub.core.jira.jira_history_entry import JiraHistoryEntry
from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_jql import JiraJql
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_picture_error import JiraPictureError
from swiss_ai_hub.core.jira.jira_project import JiraProject
from swiss_ai_hub.core.jira.jira_related_ticket import JiraRelatedTicket
from swiss_ai_hub.core.jira.jira_request_error import JiraRequestError
from swiss_ai_hub.core.jira.jira_status import JiraStatus
from swiss_ai_hub.core.jira.jira_ticket import JiraTicket
from swiss_ai_hub.core.jira.jira_ticket_comment import JiraTicketComment
from swiss_ai_hub.core.jira.jira_ticket_details import JiraTicketDetails
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_ticket_overview import JiraTicketOverview
from swiss_ai_hub.core.jira.jira_ticket_part import JiraTicketPart
from swiss_ai_hub.core.jira.jira_too_many_tickets_error import JiraTooManyTicketsError
from swiss_ai_hub.core.jira.jira_version import JiraVersion

_QUERY_TOO_LONG = (400, 414, 431)


class JiraSearchSession:
    """One signed-in Jira whose host, credentials and projects have been checked, for several reads in a row.

    Opened with `JiraTicketSearch.session`. Each clause is validated by Jira on its own before the clauses are
    validated combined: parenthesised, a clause such as ``issuetype = Bug) OR (labels = internal`` would otherwise
    close its own parentheses and escape the project restriction and every other clause, and the combination alone
    would still be valid. A clause Jira accepted is remembered, so a caller correcting another clause in a loop asks
    Jira only about what changed. `projects` holds the keys; `project_details` what Jira said of each project when the
    session was opened, its name and issue types, at no extra request.
    """

    TICKETS_ASKED_AT_ONCE: ClassVar[int] = 5
    MOST_ROUNDS_FOR_PEOPLE: ClassVar[int] = 25
    MOST_TICKETS_OF_EPICS: ClassVar[int] = 2_000

    def __init__(
        self,
        client: Annotated[JiraClient, "A client whose host, credentials and projects have been checked"],
        connection: Annotated[JiraConnectionConfig, "The connection the client was opened with; its ticket cap"],
        projects: Annotated[list[JiraProject], "The projects every ticket must belong to, as Jira described them"],
        time_zone_name: Annotated[
            str | None, "The time zone of the account's Jira profile, e.g. Europe/Zurich; None when Jira names none"
        ],
        account_id: Annotated[str | None, "What Jira calls the account by; None when it does not say"] = None,
    ):
        self._client = client
        self._connection = connection
        self.projects = [project.key for project in projects]
        self.project_details = list(projects)
        self._time_zone_name = time_zone_name
        self._account_id = account_id
        self._statuses: list[JiraStatus] | None = None
        self._custom_fields: list[JiraCustomField] | None = None
        self._problems_of: dict[str, list[str]] = {}
        self._exists_of: dict[str, bool] = {}

    @property
    def account_id(self) -> str:
        """Which account Jira signed in, the same after a new token: to notice that a connection now uses another one.
        For comparing only, never for a log or a message. On Data Center it is the user key, not what JQL finds a
        person by. Like the time zone, a missing one stops only what needs it."""
        if not self._account_id:
            raise JiraMalformedAnswerError("Jira does not say which account signed in.")
        return self._account_id

    @property
    def site(self) -> str | None:
        """Where the tickets are, as Jira gave it with the projects: a ticket is at ``<site>/browse/KEY``. None when it
        gave none, which is no reason to stop a read."""
        return next((project.site for project in self.project_details if project.site), None)

    @cached_property
    def time_zone(self) -> ZoneInfo:
        """Every time read here is in it, and Jira reads the dates of a query in it. Looked up only when needed, so a
        zone that is missing or not known here cannot stop a read that shows no times. No other zone stands in for it:
        days would then begin at another hour than in Jira's own search."""
        if not self._time_zone_name:
            raise JiraMalformedAnswerError("Jira does not name the time zone of the account's profile.")
        try:
            return ZoneInfo(self._time_zone_name)
        except (ZoneInfoNotFoundError, ValueError) as unknown:
            raise JiraMalformedAnswerError(
                f"The Jira account's time zone {self._time_zone_name} is not known here."
            ) from unknown

    async def statuses(self) -> list[JiraStatus]:
        """Jira's status list, asked for once; the only way to tell whether a status in a change history is done."""
        if self._statuses is None:
            self._statuses = [JiraStatus.from_answer(answer) for answer in await self._client.statuses()]
        return self._statuses

    async def custom_fields(self) -> list[JiraCustomField]:
        """The custom fields the projects can use, asked for once: those of one project only if it is among them. Data
        Center does not say which project a field belongs to, so its list can hold fields of other projects. An entry
        without an id or a name cannot be used and is left out, so that it does not cost the others."""
        if self._custom_fields is None:
            key_of = {project.id: project.key for project in self.project_details if project.id}
            self._custom_fields = [
                JiraCustomField.from_answer(answer, key_of[owner] if owner else None)
                for answer in await self._client.fields()
                if answer.get("custom")
                and answer.get("id")
                and answer.get("name")
                and ((owner := self._owner_of(answer)) is None or owner in key_of)
            ]
        return self._custom_fields

    @staticmethod
    def _owner_of(field: dict[str, Any]) -> str | None:
        """The id of the one project a field belongs to; empty when it is of none, but a part of a template."""
        scope = field.get("scope")
        return str((scope.get("project") or {}).get("id") or "") if scope else None

    async def versions(self) -> list[JiraVersion]:
        """Every version of the projects, archived ones included, project by project in Jira's own order."""
        return [
            JiraVersion.from_answer(answer, project)
            for project in self.projects
            for answer in await self._client.project_versions(project)
        ]

    async def first_missing_ticket(
        self, keys: Annotated[Sequence[str], "Ticket keys, e.g. ALPHA-12, in the order the condition names them"]
    ) -> str | None:
        """The first key, in the given order, that names no ticket the account may read, or None. Jira's validation
        would say so too, but only in words of the account's language.

        Keys are asked a few at a time, and asking stops at the first group with a missing key; every answer is kept
        for the session, so a correction naming the same keys asks nothing again. A pasted list of 150 keys otherwise
        cost 150 requests one after another on every query attempt.
        """
        for group in self._groups(keys):
            await self._look_up([key for key in group if key not in self._exists_of])
            missing = next((key for key in group if not self._exists_of[key]), None)
            if missing is not None:
                return missing
        return None

    @classmethod
    def _groups(cls, keys: Sequence[str]) -> list[list[str]]:
        distinct = list(dict.fromkeys(keys))
        return [
            distinct[start : start + cls.TICKETS_ASKED_AT_ONCE]
            for start in range(0, len(distinct), cls.TICKETS_ASKED_AT_ONCE)
        ]

    async def _look_up(self, keys: list[str]) -> None:
        """A failing request ends the others and is raised as itself, since callers handle `JiraError`, not a group
        of errors."""
        try:
            async with asyncio.TaskGroup() as group:
                asked = {key: group.create_task(self._client.issue_exists(key)) for key in keys}
        except ExceptionGroup as failed:
            raise failed.exceptions[0] from failed
        self._exists_of.update({key: task.result() for key, task in asked.items()})

    async def check(
        self, clauses: Annotated[Sequence[str], "JQL conditions every ticket must match; empty ones are skipped"]
    ) -> str:
        """The query the clauses make, once each has been validated alone and then all of them together.

        Each clause is stripped once, and that text is what is checked locally, sent to Jira, remembered and
        composed. Raises `JiraInvalidQueryError` naming the first failing clause by its index in ``clauses``, or no
        index when only the combination fails. Nothing is searched.
        """
        stripped = [clause.strip() for clause in clauses]
        composed = JiraJql.compose(self.projects, stripped)
        unchecked = [clause for clause in dict.fromkeys(stripped) if clause and clause not in self._problems_of]
        if unchecked:
            answers = await self._client.jql_problems(unchecked)
            self._problems_of.update(zip(unchecked, answers, strict=True))
        for index, clause in enumerate(stripped):
            if clause and self._problems_of[clause]:
                raise JiraInvalidQueryError(self._problems_of[clause], clause_index=index)
        [combined] = await self._client.jql_problems([composed])
        if combined:
            raise JiraInvalidQueryError(combined)
        return composed

    async def tickets(
        self, clauses: Annotated[Sequence[str], "JQL conditions every ticket must match; empty ones are skipped"]
    ) -> list[JiraTicket]:
        """Every matching ticket, ordered by project and number, after `check`; more than the connection's
        ``max_tickets`` fails instead of being cut short."""
        hits = await self._hits(
            await self.check(clauses), JiraTicket.FIELDS, rendered=True, limit=self._connection.max_tickets
        )
        return self._in_order([JiraTicket.from_search_hit(hit) for hit in hits])

    async def overviews(
        self,
        clauses: Annotated[Sequence[str], "JQL conditions every ticket must match; empty ones are skipped"],
        fields: Annotated[Collection[JiraTicketField], "The fields to load; no others are asked for"],
        *,
        limit: Annotated[int, "More matching tickets than this fail instead of being cut short"],
        keys: Annotated[Sequence[str] | None, "Only these tickets; those that cannot be read are left out"] = None,
        changes: Annotated[
            JiraTicketField | Literal["any"] | None, "Also load the changes of this field, or of every field"
        ] = None,
        ranked: Annotated[bool, "In backlog order, highest first, instead of by project and number"] = False,
        custom_fields: Annotated[Collection[JiraCustomField], "Of `custom_fields()`, also to load"] = (),
    ) -> list[JiraTicketOverview]:
        """Every matching ticket with just the fields asked for, ordered by project and number.

        With ``changes`` each ticket carries its whole history, limited to that field; a history Jira does not hand
        out whole fails the read. The limit applies to the tickets, before any history is looked at.

        Only Jira knows the backlog order, so ``ranked`` tickets stay as it returns them. A Jira without that order
        raises `JiraInvalidQueryError` with ``only_backlog_order``.
        """
        if isinstance(changes, JiraTicketField) and not changes.has_history:
            raise ValueError(f"Jira records no changes of {changes.value}; an empty history would read as unchanged.")
        jql = await self._checked(clauses, keys)
        if jql is None:
            return []
        if ranked:
            await self._require_backlog_order(jql)
        loaded = [*(field.value for field in fields), *(field.id for field in custom_fields)] or ["key"]
        hits = await self._hits(jql, loaded, limit=limit, for_histories=changes is not None, ranked=ranked)
        histories = await self._histories(hits, changes) if changes is not None else {}
        overviews = [
            JiraTicketOverview.from_search_hit(
                hit, fields, self.time_zone, self.projects, histories.get(hit["id"]), custom_fields
            )
            for hit in hits
        ]
        return overviews if ranked else self._in_order(overviews)

    async def people(
        self,
        clauses: Annotated[Sequence[str], "JQL conditions of the tickets to look at"],
        field: Annotated[Literal["assignee", "reporter"], "Whose people to list"],
    ) -> list[JiraPerson] | None:
        """Everyone who is assignee or reporter of a matching ticket, or None when a complete list is not possible.

        Jira answers an unknown name with no tickets and no error, so a name can only be checked against everyone
        there is. Each round leaves out the people already seen, so few searches list them all however many tickets
        there are. Every round is checked first, because Cloud answers an invalid query with no tickets, which would
        read as "nobody left".
        """
        seen: dict[str, JiraPerson] = {}
        for _ in range(self.MOST_ROUNDS_FOR_PEOPLE):
            page = await self._people_besides(seen, clauses, field)
            if page is None:
                return None
            if not page:
                return list(seen.values())
            found = [JiraPerson.from_answer((hit.get("fields") or {}).get(field)) for hit in page]
            new = {person.id: person for person in found if person and person.id not in seen}
            if not new:
                return None
            seen |= new
        return None

    async def details(
        self,
        keys: Annotated[Sequence[str], "Ticket keys, e.g. ALPHA-12"],
        clauses: Annotated[Sequence[str], "JQL conditions the tickets must also match, e.g. an admin's filter"],
        include: Annotated[Collection[JiraTicketPart], "The parts to load besides the fields and the description"],
        custom_fields: Annotated[Collection[JiraCustomField], "Of `custom_fields()`, also to load"] = (),
    ) -> list[JiraTicketDetails]:
        """The tickets among the keys that are within the scope, ordered by project and number. A key that is outside
        it, or names no ticket, is left out alike: a caller cannot tell the two apart, and must not."""
        jql = await self._checked(clauses, keys)
        if jql is None:
            return []
        with_history = JiraTicketPart.HISTORY in include
        fields = [*JiraTicketDetails.FIELDS, *(field.id for field in custom_fields)]
        hits = await self._hits(jql, fields, rendered=True, limit=len(keys), for_histories=with_history)
        histories = await self._histories(hits, "any") if with_history else {}
        related = JiraTicketPart.RELATED in include
        epic_tickets = await self._tickets_of_epics(hits, clauses) if related else {}
        tickets = [
            JiraTicketDetails.from_search_hit(
                hit,
                self.time_zone,
                self.projects,
                comments=await self._comments(hit) if JiraTicketPart.COMMENTS in include else None,
                related=JiraRelatedTicket.all_of(hit["fields"], self.projects) if related else None,
                epic_tickets=epic_tickets.get(hit["key"]),
                history=histories.get(hit["id"]),
                custom_fields=custom_fields,
            )
            for hit in hits
        ]
        return sorted(tickets, key=lambda ticket: (ticket.overview.project, ticket.overview.number))

    async def picture(
        self,
        ticket: Annotated[JiraTicketDetails, "The ticket whose text shows the picture"],
        attachment_id: Annotated[str, "The id of one of its `pictures`"],
    ) -> bytes:
        """Only what the text that was read shows, so no id from a ticket's text can fetch another ticket's file.
        `JiraPictureError` when the picture is not read; the ticket can still be answered from."""
        for attachment in ticket.pictures:
            if attachment.id == attachment_id:
                return await self._client.attachment_bytes(attachment)
        raise JiraPictureError(f"No picture {attachment_id} is shown in the text read of {ticket.key}.")

    async def _require_backlog_order(self, jql: str) -> None:
        """Asked about a query already found valid, so what fails now is the order. Cloud would answer the search with
        no tickets."""
        [problems] = await self._client.jql_problems([self._client.in_order(jql, ranked=True)])
        if problems:
            raise JiraInvalidQueryError(problems, only_backlog_order=True)

    async def _checked(self, clauses: Sequence[str], keys: Sequence[str] | None) -> str | None:
        """The composed query, limited to the keys if there are any; None when none of them names a ticket.

        Jira may refuse a query for one key that does not exist. Such keys are then looked up and left out.
        """
        if keys is None:
            return await self.check(clauses)
        if not keys:
            return None
        try:
            return await self.check([*clauses, self._key_clause(keys)])
        except JiraInvalidQueryError as refused:
            if refused.clause_index != len(clauses):
                raise
            for group in self._groups(keys):
                await self._look_up([key for key in group if key not in self._exists_of])
            existing = [key for key in keys if self._exists_of[key]]
            if len(existing) == len(keys):
                raise
        return await self.check([*clauses, self._key_clause(existing)]) if existing else None

    @staticmethod
    def _key_clause(keys: Sequence[str]) -> str:
        return f"key in ({', '.join(JiraJql.string_literal(key) for key in dict.fromkeys(keys))})"

    async def _hits(self, jql: str, fields: list[str], **search: Any) -> list[dict[str, Any]]:
        hits = [hit async for page in self._client.search(jql, fields, **search) for hit in page]
        self._require_permitted(hits)
        return hits

    def _require_permitted(self, hits: list[dict[str, Any]]) -> None:
        """Each clause was validated alone, but a ticket of a project nobody configured must still never reach an
        agent's answer: Jira answered something other than what it was asked."""
        for hit in hits:
            if JiraTicket.project_of(hit["key"]) not in self.projects:
                raise JiraMalformedAnswerError(
                    f"Jira returned {hit['key']}, which is outside the configured projects; the search was scoped to "
                    f"{', '.join(self.projects)}."
                )

    @staticmethod
    def _in_order[T: (JiraTicket, JiraTicketOverview)](tickets: list[T]) -> list[T]:
        return sorted(tickets, key=lambda ticket: (ticket.project, ticket.number))

    async def _histories(
        self, hits: list[dict[str, Any]], changes: JiraTicketField | Literal["any"]
    ) -> dict[str, list[JiraHistoryEntry]]:
        field = None if changes == "any" else JiraTicketField(changes)
        histories = await self._client.histories(hits, field.value if field else None)
        return {
            ticket_id: JiraHistoryEntry.newest_first(entries, self.time_zone, field)
            for ticket_id, entries in histories.items()
        }

    async def _people_besides(
        self, seen: dict[str, JiraPerson], clauses: Sequence[str], field: str
    ) -> list[dict[str, Any]] | None:
        """A page of tickets of other people; None when Jira refuses the list of those already seen, e.g. for an id it
        no longer knows, or because the query became too long."""
        if not seen:
            jql = await self.check([*clauses, f"{field} IS NOT EMPTY"])
            return await self._page(jql, field)
        listed = ", ".join(JiraJql.string_literal(person_id) for person_id in seen)
        try:
            return await self._page(await self.check([*clauses, f"{field} not in ({listed})"]), field)
        except JiraInvalidQueryError:
            return None
        except JiraRequestError as refused:
            if refused.status_code not in _QUERY_TOO_LONG:
                raise
            return None

    async def _page(self, jql: str, field: str) -> list[dict[str, Any]]:
        page = await self._client.first_page(jql, [field])
        self._require_permitted(page)
        return page

    async def _comments(self, hit: dict[str, Any]) -> list[JiraTicketComment]:
        """Newest first. A ticket whose search answer holds every comment costs no further request."""
        if JiraTicketComment.are_all_embedded(hit):
            found = JiraTicketComment.embedded_in(hit)
        else:
            found = [(answer, answer.get("renderedBody")) for answer in await self._client.comments(hit["key"])]
        site, pictures = JiraTicket.site_of(hit), JiraTicketDetails.file_names(hit)
        comments = [
            JiraTicketComment.from_answer(answer, html, pictures, site, self.time_zone) for answer, html in found
        ]
        return sorted(comments, key=lambda comment: (comment.created, int(comment.id)), reverse=True)

    async def _tickets_of_epics(
        self, hits: list[dict[str, Any]], clauses: Sequence[str]
    ) -> dict[str, list[JiraRelatedTicket]]:
        """By the epic's key. Jira does not embed them, so they are searched, within the same scope as every ticket;
        nothing is asked on Data Center, where no ticket says it is an epic."""
        epics = [hit["key"] for hit in hits if JiraTicketDetails.holds_tickets(hit)]
        if not epics:
            return {}
        listed = ", ".join(JiraJql.string_literal(key) for key in epics)
        jql = await self.check([*clauses, f"parent in ({listed})"])
        fields = ["summary", "status", "issuetype", "parent"]
        try:
            children = await self._hits(jql, fields, limit=self.MOST_TICKETS_OF_EPICS)
        except JiraTooManyTicketsError as too_many:
            raise JiraTooManyTicketsError(too_many.limit, too_many.counted, epics) from too_many
        found: dict[str, list[JiraRelatedTicket]] = {key: [] for key in epics}
        for hit in children:
            found[hit["fields"]["parent"]["key"]].append(
                JiraRelatedTicket.from_answer("ticket of this epic", hit, self.projects)
            )
        return found
