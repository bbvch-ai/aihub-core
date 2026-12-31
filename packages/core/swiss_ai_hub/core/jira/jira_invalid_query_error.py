from typing import Annotated

from swiss_ai_hub.core.jira.jira_error import JiraError


class JiraInvalidQueryError(JiraError):
    """The JQL is malformed or names something Jira does not know, such as a field or a fix version.

    Raised before the search, because Jira Cloud answers an invalid query with no tickets instead of an error.
    ``clause_index`` lets a caller tell whose clause failed, e.g. an administrator's filter from a model's condition.
    """

    def __init__(
        self,
        problems: Annotated[list[str], "Jira's own words for each problem, or the local check's"],
        clause_index: Annotated[
            int | None,
            "The first failing clause in the caller's order, at the first stage that failed (the local check, then "
            "Jira); None when only the clauses combined fail",
        ] = None,
        only_backlog_order: Annotated[
            bool, "The query itself is valid, and only sorting it by backlog order is refused"
        ] = False,
    ):
        super().__init__(f"The JQL query is invalid: {'; '.join(problems)}")
        self.problems = problems
        self.clause_index = clause_index
        self.only_backlog_order = only_backlog_order
