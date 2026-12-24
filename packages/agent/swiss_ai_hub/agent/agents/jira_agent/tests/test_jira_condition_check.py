"""What a condition may hold, by who wrote it: a model is sent to the right argument, the user's own JQL runs."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause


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
    "condition",
    [
        "",
        "assignee IS EMPTY",
        "assignee is not EMPTY",
        'assignee in membersOf("x")',
        'issue in linkedIssues("ENG-1", "blocks")',
        "filter = 12",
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
    clause = JiraConditionClause.read(f"{condition} && priority = High")[0]

    assert (clause.field, clause.values, clause.excludes) == (field, values, excludes)


def test_a_not_belongs_to_the_clause_right_after_it_only():
    clauses = JiraConditionClause.read("NOT type = Bug AND status = Done OR (priority = High || labels = a)")

    assert [(clause.field, clause.under_not) for clause in clauses] == [
        ("type", True),
        ("status", False),
        ("priority", False),
        ("labels", False),
    ]
