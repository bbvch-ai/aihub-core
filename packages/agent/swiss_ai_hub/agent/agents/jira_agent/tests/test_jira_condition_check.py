"""What a condition may hold, by who wrote it: a model is sent to the right argument, the user's own JQL runs."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T


@pytest.mark.parametrize(
    ("condition", "kind", "advice"),
    [
        ('assignee = "Anna"', "person", "name in the argument assignee"),
        ("Reporter=anna", "person", "name in the argument reporter"),
        ('"assignee" in (EMPTY, "Anna")', "person", "name in the argument assignee"),
        ('assignee != "Anna"', "person", "group_by assignee"),
        ('assignee not in ("Anna")', "person", "group_by assignee"),
        ('NOT assignee = "Anna"', "person", "group_by assignee"),
        ('assignee was "Anna"', "person", "in the past cannot be asked for"),
        ('assignee changed from "Anna"', "person", "in the past cannot be asked for"),
        ('assignee changed by "Anna"', "person", "argument changed_by"),
        ('status changed by "Anna"', "person", "argument changed_by"),
        ('status changed to Done after "2026-01-01" by ("Anna", "Jan")', "person", "argument changed_by"),
        ('status was Done BY "Anna" AND project = ENG', "person", "argument changed_by"),
        ("watcher = anna", "person", "cannot be asked for by watcher"),
        ("creator = anna", "person", "cannot be asked for by creator"),
        ("voter = anna", "person", "cannot be asked for by voter"),
        ("worklogAuthor = anna", "person", "cannot be asked for by worklogauthor"),
        ('description !~ "crash"', "words", "terms_in description"),
        ('text ~ "crash"', "words", "terms_in title_or_description"),
        ("summary ~ crash", "words", "terms_in title"),
        ('project = ENG AND (type = Bug OR comment ~ "crash")', "words", "terms_in comments"),
    ],
)
def test_a_model_is_sent_to_the_argument_and_the_user_gets_a_note(condition: str, kind: str, advice: str):
    with pytest.raises(JiraCallRefusedError, match=advice) as refused:
        JiraConditionCheck.refuse_written(condition)

    assert refused.value.reason is RefusalReason.INVALID_QUERY
    notes = JiraConditionCheck.notes_on_typed(condition)
    assert [problem.kind for problem in notes] == [kind]
    assert notes[0].note in (JiraConditionCheck.UNKNOWN_NAME, JiraConditionCheck.WHOLE_WORDS)


@pytest.mark.parametrize(
    "condition",
    ["assignee = currentUser()", "project = ENG AND reporter in (CURRENTUSER ( ))", "status was Done by currentUser()"],
)
def test_the_assistants_own_account_is_refused_whoever_wrote_it(condition: str):
    for check in (JiraConditionCheck.refuse_written, JiraConditionCheck.notes_on_typed):
        with pytest.raises(JiraCallRefusedError, match="not the user. Ask the user for the name"):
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
    for check in (JiraConditionCheck.refuse_written, JiraConditionCheck.notes_on_typed):
        with pytest.raises(JiraCallRefusedError, match="would mean this assistant's own account in Jira"):
            check(f"project = ENG AND issue in {call}")


@pytest.mark.parametrize(
    ("call", "advice"),
    [
        ('updatedBy("Anna", "-7d")', "argument changed_by"),
        ("approver(Anna)", "cannot be asked for by approver"),
        ('pendingBy("Anna")', "cannot be asked for by pendingBy"),
        ('pendingApprovalBy("Anna")', "cannot be asked for by pendingApprovalBy"),
    ],
)
def test_a_function_that_takes_a_name_is_treated_like_a_person(call: str, advice: str):
    with pytest.raises(JiraCallRefusedError, match=advice):
        JiraConditionCheck.refuse_written(f"issue in {call}")
    assert [problem.note for problem in JiraConditionCheck.notes_on_typed(f"issue in {call}")] == [
        JiraConditionCheck.UNKNOWN_NAME
    ]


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

    assert JiraConditionCheck.notes_on_typed(condition) == []


def test_every_problem_is_named_at_once():
    with pytest.raises(JiraCallRefusedError) as refused:
        JiraConditionCheck.refuse_written('assignee = "Anna" AND text ~ "crash" AND text ~ "leak"')

    assert str(refused.value).count("argument assignee") == 1
    assert str(refused.value).count("argument terms") == 1


def test_the_note_on_a_name_offers_the_search_by_name_when_nothing_is_found():
    assert "search by the person's name" in JiraConditionCheck.SEARCH_BY_NAME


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


@pytest.mark.parametrize(
    ("condition", "allowed"),
    [
        ("status = Done", "Done"),
        ("NOT (status = Done OR status = Closed)", "In Progress, Odd, To Do, Won't do"),
        ("status != Done AND status != Closed AND (type = Bug OR type = Task)", "In Progress, Odd, To Do, Won't do"),
        ("NOT (type = Bug OR status = Done)", "Closed, In Progress, Odd, To Do, Won't do"),
        ("NOT (statusCategory != Done AND type = Bug)", "Closed, Done, Won't do"),
        ("statusCategory = Done AND NOT (status in (Closed, Done))", "Won't do"),
        ("status = Done OR priority = High", "Done"),
        ("(" * 3000 + "status = Done" + ")" * 3000, "Done"),
        ("status = Done) OR (status = Closed", "Closed, Done"),
        ("project = ENG", None),
        ("status was Done", None),
        ("", None),
    ],
)
def test_the_statuses_a_condition_allows(condition: str, allowed: str | None):
    ids = JiraCondition.read(condition).statuses_allowed(T.STATUSES)

    assert (", ".join(sorted({status.name for status in T.STATUSES if status.id in ids})) if ids else ids) == allowed
