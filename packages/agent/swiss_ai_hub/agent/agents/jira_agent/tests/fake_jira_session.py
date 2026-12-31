"""A `JiraSearchSession` stand-in: core's own local checks, then Jira's verdict on each clause as a test scripts it."""

from collections.abc import Sequence

from swiss_ai_hub.core.jira import JiraInvalidQueryError, JiraJql, JiraProject, JiraTicket, JiraVersion

NAMES = {"ALPHA": "Alpha Portal", "BETA": "Beta Mobile"}


class FakeJiraSession:
    account_id = "account-1"

    def __init__(
        self,
        projects: Sequence[str] = ("ALPHA",),
        project_details: Sequence[JiraProject] | None = None,
        versions: Sequence[JiraVersion] = (),
        rejected: dict[str, list[str]] | None = None,
        rejected_combined: Sequence[str] = (),
        tickets: Sequence[JiraTicket] = (),
        existing_keys: Sequence[str] | None = None,
    ):
        self.project_details = (
            list(project_details)
            if project_details is not None
            else [
                JiraProject(key=key, name=NAMES.get(key, key.capitalize()), issue_types=["Bug", "Story", "Task"])
                for key in projects
            ]
        )
        self.projects = [project.key for project in self.project_details]
        self._versions = list(versions)
        self._rejected = rejected or {}
        self._rejected_combined = set(rejected_combined)
        self._tickets = list(tickets)
        self._existing_keys = {ticket.key for ticket in tickets} if existing_keys is None else set(existing_keys)
        self.looked_up: list[str] = []
        self.checked: list[list[str]] = []
        self.searched: list[list[str]] = []

    async def versions(self) -> list[JiraVersion]:
        return list(self._versions)

    async def first_missing_ticket(self, keys: Sequence[str]) -> str | None:
        self.looked_up.extend(keys)
        return next((key for key in dict.fromkeys(keys) if key not in self._existing_keys), None)

    async def check(self, clauses: Sequence[str]) -> str:
        stripped = [clause.strip() for clause in clauses]
        self.checked.append(stripped)
        composed = JiraJql.compose(self.projects, stripped)
        for index, clause in enumerate(stripped):
            if clause in self._rejected:
                raise JiraInvalidQueryError(self._rejected[clause], clause_index=index)
        if self._rejected_combined & set(stripped):
            raise JiraInvalidQueryError(["Jira cannot run the combined query."])
        return composed

    async def tickets(self, clauses: Sequence[str]) -> list[JiraTicket]:
        await self.check(clauses)
        self.searched.append([clause.strip() for clause in clauses])
        return list(self._tickets)
