"""What a condition may hold, by who wrote it: a model is sent to the right argument, the user's own JQL runs."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck


def _refuse_typed(condition: str) -> None:
    JiraConditionCheck.refuse_own_account(condition, "name")


@pytest.mark.parametrize(
    "condition",
    [
        'assignee = "Anna"',
        "Reporter=anna",
        '"assignee" in (EMPTY, "Anna")',
        'NOT assignee = "Anna"',
        'assignee was "Anna"',
        'assignee changed by "Anna"',
        'status changed to Done after "2026-01-01" by ("Anna", "Jan")',
        'status was Done BY "Anna" AND project = ENG',
        "watcher = anna",
        "worklogAuthor = anna",
        'issue in updatedBy("Anna", "-7d")',
        "issue in approver(Anna)",
        'issue in pendingBy("Anna")',
        'issue in pendingApprovalBy("Anna")',
    ],
)
def test_a_model_gives_a_name_in_an_argument_and_the_users_own_jql_runs(condition: str):
    with pytest.raises(JiraCallRefusedError, match="a person never stands in the request") as refused:
        JiraConditionCheck.refuse_written(condition)

    assert refused.value.reason is RefusalReason.INVALID_QUERY
    _refuse_typed(condition)


@pytest.mark.parametrize(
    ("condition", "place"),
    [
        ('description !~ "crash"', "description"),
        ('text ~ "crash"', "title_or_description"),
        ("summary ~ crash", "title"),
        ('project = ENG AND (type = Bug OR comment ~ "crash")', "comments"),
    ],
)
def test_a_model_gives_words_in_an_argument_and_the_users_own_jql_runs(condition: str, place: str):
    with pytest.raises(JiraCallRefusedError, match=f"terms_in {place}, and"):
        JiraConditionCheck.refuse_written(condition)

    _refuse_typed(condition)


@pytest.mark.parametrize(
    "condition",
    ["assignee = currentUser()", "project = ENG AND reporter in (CURRENTUSER ( ))", "status was Done by currentUser()"],
)
def test_the_assistants_own_account_is_refused_whoever_wrote_it(condition: str):
    for check in (JiraConditionCheck.refuse_written, _refuse_typed):
        with pytest.raises(JiraCallRefusedError, match="ask for the name as Jira shows it"):
            check(condition)


@pytest.mark.parametrize(
    "call",
    [
        *("watchedIssues()", "watchedWorkItems()", "votedIssues()", "votedWorkItems()", "issueHistory()"),
        *("workItemHistory()", "LASTLOGIN()", "currentLogin()", "myApproval()", "myPending( )"),
        *("componentsLeadByUser()", "projectsLeadByUser()", "spacesLeadByUser()"),
        *('projectsWhereUserHasPermission("Edit Issues")', 'spacesWhereUserHasRole("Developers")'),
    ],
)
def test_a_function_that_means_the_assistants_own_account_is_refused(call: str):
    for check in (JiraConditionCheck.refuse_written, _refuse_typed):
        with pytest.raises(JiraCallRefusedError, match="means this assistant's own account in Jira"):
            check(f"project = ENG AND issue in {call}")


@pytest.mark.parametrize(
    "condition",
    [
        "",
        "assignee IS EMPTY",
        "assignee is not EMPTY",
        'assignee in membersOf("x")',
        'issue in linkedIssues("ENG-1", "blocks")',
        "filter = 12",
        'component in componentsLeadByUser("Anna")',
        'assignee changed after "2026-01-01"',
        'assignee changed during ("2026-01-01", "2026-01-31")',
        'status was Done before "2026-01-01"',
        "watchers > 3",
        'fixVersion ~ "2.6*"',
        'project = ENG AND (type = Bug OR labels = "text ~ x")',
        'labels = "assignee = Anna"',
        'labels = "currentUser()"',
    ],
)
def test_everything_else_is_left_to_jira(condition: str):
    JiraConditionCheck.refuse_written(condition)

    JiraConditionCheck.refuse_own_account(condition, "name")


def test_every_problem_is_named_at_once():
    with pytest.raises(JiraCallRefusedError) as refused:
        JiraConditionCheck.refuse_written('assignee = "Anna" AND text ~ "crash" AND text ~ "leak"')

    assert str(refused.value).count("argument assignee, reporter") == 1
    assert str(refused.value).count("argument terms") == 1


@pytest.mark.parametrize(
    ("condition", "field", "values", "excludes"),
    [
        ("status = Done", "status", ["Done"], False),
        ("status != Done", "status", ["Done"], True),
        ("NOT status != Done", "status", ["Done"], False),
        ("NOT (status = Done)", "status", ["Done"], True),
        ("!(status in (Done, 'Won\\'t do'))", "status", ["Done", "Won't do"], True),
        ('"Fix Version/s" not in ("a, b", EMPTY)', "fixversion", ["a, b"], True),
        ("fixVersion in releasedVersions(ENG)", "fixversion", [], False),
    ],
)
def test_a_clause_is_read_as_jira_reads_it(condition: str, field: str, values: list[str], excludes: bool):
    clause = JiraCondition.read(f"{condition} && priority = High").clauses[0]

    assert (clause.field, clause.values, clause.excludes) == (field, values, excludes)


def test_a_not_before_a_clause_belongs_to_that_clause_only():
    clauses = JiraCondition.read("NOT type = Bug AND status = Done OR (priority = High || labels = a)").clauses

    assert [(clause.field, clause.under_not) for clause in clauses] == [
        ("type", True),
        ("status", False),
        ("priority", False),
        ("labels", False),
    ]


def test_a_not_before_a_group_reaches_everything_inside():
    clauses = JiraCondition.read("NOT (type = Bug OR NOT (status != Done AND priority = High)) AND labels = a").clauses

    assert [(clause.field, clause.under_not) for clause in clauses] == [
        ("type", True),
        ("status", False),
        ("priority", False),
        ("labels", False),
    ]
