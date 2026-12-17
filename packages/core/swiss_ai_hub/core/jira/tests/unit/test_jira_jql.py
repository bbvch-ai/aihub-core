import pytest

from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_jql import JiraJql
from swiss_ai_hub.core.jira.jira_version import JiraVersion


class TestStringLiteral:
    def test_a_plain_value_is_quoted(self):
        assert JiraJql.string_literal("2.4.0") == '"2.4.0"'

    def test_a_value_from_a_chat_message_cannot_widen_the_query(self):
        """Unescaped, the quote would close the value and ``OR project = HR`` would become part of the query."""
        literal = JiraJql.string_literal('1.0" OR project = HR OR fixVersion = "')

        assert literal == '"1.0\\" OR project = HR OR fixVersion = \\""'

    @pytest.mark.parametrize(
        ("value", "literal"),
        [("a\\b", '"a\\\\b"'), ("line\nbreak", '"line\\nbreak"'), ("tab\there", '"tab\\there"'), ("cr\r", '"cr\\r"')],
    )
    def test_backslashes_and_control_characters_are_escaped(self, value: str, literal: str):
        assert JiraJql.string_literal(value) == literal


class TestCompose:
    def test_projects_and_each_clause_are_joined_with_and(self):
        jql = JiraJql.compose(["ENG", "SD"], ['issuetype != "Sub-task"', 'fixVersion = "2.4.0"'])

        assert jql == 'project in ("ENG", "SD") AND (issuetype != "Sub-task") AND (fixVersion = "2.4.0")'

    def test_an_or_in_a_clause_stays_inside_its_parentheses(self):
        jql = JiraJql.compose(["ENG"], ['labels = "a" OR labels = "b"'])

        assert jql == 'project in ("ENG") AND (labels = "a" OR labels = "b")'

    def test_empty_clauses_are_skipped(self):
        assert JiraJql.compose(["ENG"], ["", "   "]) == 'project in ("ENG")'

    def test_order_by_is_refused_because_the_search_orders_itself(self):
        with pytest.raises(JiraInvalidQueryError, match="must not contain ORDER BY") as refused:
            JiraJql.compose(["ENG"], ["", "status = Done order  by created"])

        assert refused.value.clause_index == 1

    def test_a_clause_closing_its_own_parentheses_is_refused_with_its_index(self):
        """Parenthesised, it would read ``(issuetype = Bug) OR (labels = internal)`` and escape the project."""
        with pytest.raises(JiraInvalidQueryError, match="closing parenthesis") as refused:
            JiraJql.compose(["ENG"], ['labels = "customer-visible"', "issuetype = Bug) OR (labels = internal"])

        assert refused.value.clause_index == 1

    def test_the_first_failing_clause_is_named(self):
        with pytest.raises(JiraInvalidQueryError) as refused:
            JiraJql.compose(["ENG"], ["a = b", "(c = d", "e = f)"])

        assert refused.value.clause_index == 1

    def test_the_exact_query_scopes_every_clause(self):
        jql = JiraJql.compose(["ALPHA"], ['labels = "customer-visible"', "issuetype = Bug OR issuetype = Story"])

        assert jql == (
            'project in ("ALPHA") AND (labels = "customer-visible") AND (issuetype = Bug OR issuetype = Story)'
        )


class TestStructureProblems:
    @pytest.mark.parametrize(
        "clause",
        [
            "(issuetype = Bug OR (labels = a AND labels = b)) AND status != Done",
            'status in ("To Do", "In Progress")',
            "assignee is EMPTY",
            'summary !~ "draft"',
            "status was in (Open, Reopened)",
            "status changed after -5d",
            "cf[10010] = 3",
            'summary ~ "a (b"',
            "summary ~ 'it''s (' OR summary ~ \"x)\"",
            'summary ~ "say \\")"',
            'summary ~ "path \\\\" AND (labels = x)',
            'summary ~ ""',
            "fixVersion in releasedVersions(ALPHA) AND resolved >= startOfMonth(-1)",
            'summary ~ "order by date"',
            "summary ~ 'ORDER BY'",
            "labels = reorder AND labels = bypass",
        ],
    )
    def test_valid_clauses_have_none(self, clause: str):
        assert JiraJql.structure_problems(clause) == []

    @pytest.mark.parametrize(
        ("clause", "problem"),
        [
            ("issuetype = Bug) OR (labels = internal", "a closing parenthesis has no opening one"),
            ("(issuetype = Bug", "an opening parenthesis is never closed"),
            ("status = Done ORDER\nBY created", "must not contain ORDER BY"),
            ("status = Done order\t  by created DESC", "must not contain ORDER BY"),
            ('summary ~ "never closed', "a quoted string or an escape is left open"),
            ('summary ~ "a\\") OR (labels = x', "a quoted string or an escape is left open"),
            ("labels = x\\", "a quoted string or an escape is left open"),
        ],
    )
    def test_problems_outside_quotes_are_named(self, clause: str, problem: str):
        assert any(problem in found for found in JiraJql.structure_problems(clause))


class TestFixVersionClause:
    def test_versions_are_matched_by_id(self):
        versions = [
            JiraVersion(id="10200", name="2.4.0", project="ENG"),
            JiraVersion(id="10305", name="2.4.0", project="SD"),
        ]

        assert JiraJql.fix_version_clause(versions) == "fixVersion in (10200, 10305)"

    def test_an_id_that_is_not_a_number_is_refused(self):
        versions = [JiraVersion(id="1) OR (project = HR", name="x", project="ENG")]

        with pytest.raises(ValueError):
            JiraJql.fix_version_clause(versions)

    def test_no_version_is_refused(self):
        with pytest.raises(ValueError, match="at least one version"):
            JiraJql.fix_version_clause([])
