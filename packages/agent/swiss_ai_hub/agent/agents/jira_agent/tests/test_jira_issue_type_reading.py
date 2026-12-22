"""Which issue types a condition chose that the request does not name: the reading must fire for "features and
enhancements" read as Story and Epic, and stay silent wherever the user wrote the type in any common form."""

import pytest
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraProject

from swiss_ai_hub.agent.agents.jira_agent.jira_issue_type_reading import JiraIssueTypeReading
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote

GHC = [
    JiraProject(key="GHC", name="GitHub aihub-core (import)", issue_types=["Bug", "Story", "Task", "Epic", "Sub-task"])
]


def _read(condition: str, request: str, earlier: list[str] | None = None, covered: list[str] | None = None):
    return JiraIssueTypeReading.unnamed(condition, request, earlier or [], GHC, covered or [])


def test_features_and_enhancements_read_as_stories_and_epics_are_named_with_the_other_listed_types():
    """F-0326: the answer presented six stories as the release's features without saying so."""
    note = _read('issuetype in ("Story","Epic") AND fixVersion = "0.326"', "Features and enhancements in 0.326")

    assert note == JiraQueryNote(
        kind="issue_type_read",
        field="issuetype",
        values=["Story", "Epic"],
        used=["Story", "Epic"],
        others=["Bug", "Task"],
    )
    assert note.sentence(LocaleHandler("en")) == (
        "*The query chose the issue types Story, Epic, which the request does not name; it selected only Story, Epic. "
        "The projects also list Bug, Task.*"
    )
    assert note.fact() == "the query chose the issue types Story, Epic, which the request does not name"


def test_defects_read_as_bugs_are_named():
    assert _read('issuetype = "Bug"', "Which defects were fixed?").values == ["Bug"]


def test_a_follow_up_naming_no_type_reads_the_types_the_earlier_request_named():
    """The UA chain: "only the bugs", then "compare with 0.326", written as all three types."""
    note = _read('issuetype in ("Bug","Story","Task")', "compare with 0.326", earlier=["only the bugs"])

    assert (note.values, note.used, note.others) == (["Story", "Task"], ["Bug", "Story", "Task"], ["Epic"])


def test_a_follow_up_naming_a_type_reads_only_itself():
    assert _read('issuetype = "Story"', "only the stories", earlier=["bugs in 0.327"]) is None
    assert _read('issuetype = "Bug"', "only the stories", earlier=["bugs in 0.327"]).values == ["Bug"]


def test_the_alone_sentence_leaves_out_the_other_types_when_there_are_none():
    note = _read("issuetype in (Bug, Story, Task, Epic)", "What is in 0.327?")

    assert note.others == []
    assert note.sentence(LocaleHandler("en")) == (
        "*The query chose the issue types Bug, Story, Task, Epic, which the request does not name; it selected only "
        "Bug, Story, Task, Epic.*"
    )


@pytest.mark.parametrize(
    ("request_text", "condition"),
    [
        ("Bug fixes in 0.327", 'issuetype = "Bug"'),
        ("bugs", "issuetype = Bug"),
        ("stories", "issuetype = Story"),
        ("sub-tasks", 'issuetype = "Sub-task"'),
        ("subtasks", 'issuetype = "Sub-task"'),
        ("(Bug, Story, Task)", "issuetype in (Bug, Story, Task)"),
        ("bugs", "issueType = Bug"),
        ("bugs", "type = Bug"),
        ("Aufgaben in 0.327", "issuetype = Task"),
        ("Welche Fehler wurden behoben?", "issuetype = Bug"),
        ("Les sous-tâches de 0.327", 'issuetype = "Sub-task"'),
        ("Epics", "issuetype = Epic"),
    ],
)
def test_a_type_the_request_writes_in_any_common_form_is_named(request_text: str, condition: str):
    assert _read(condition, request_text) is None


@pytest.mark.parametrize(
    "condition",
    ["issuetype in standardIssueTypes()", "issuetype = 10001", "issuetype != Story", 'NOT issuetype = "Story"'],
    ids=["function", "id", "negated", "under NOT"],
)
def test_a_function_an_id_or_an_excluded_type_is_never_read(condition: str):
    assert _read(condition, "What is in 0.327?") is None


def test_a_type_another_note_names_is_not_named_again():
    assert _read('issuetype = "Bug"', "Which defects were fixed?", covered=["Defect", "Bug"]) is None


@pytest.mark.parametrize(
    ("request_text", "condition", "values"),
    [
        ("New features in 0.327", 'fixVersion = "0.327" AND (issuetype = Story OR summary ~ "feature")', ["Story"]),
        (
            "Features and enhancements in 0.326",
            'fixVersion = "0.326" AND (issuetype in (Story, Epic) OR labels = enhancement)',
            ["Story", "Epic"],
        ),
        ("Features in 0.327", 'issuetype = Story OR fixVersion = "0.327"', ["Story"]),
    ],
    ids=["OR in a group", "OR with a label", "OR at the top"],
)
def test_a_type_clause_under_an_or_is_named_without_saying_it_selected_only_those_types(
    request_text: str, condition: str, values: list[str]
):
    """R24-2: the query also selects Bugs and Tasks whose summary says "feature"."""
    note = _read(condition, request_text)

    assert note == JiraQueryNote(kind="issue_type_read", field="issuetype", values=values)
    assert note.sentence(LocaleHandler("en")) == (
        f"*The query chose the issue types {', '.join(values)}, which the request does not name.*"
    )
    for locale in ("de", "fr", "it"):
        assert "%{" not in note.sentence(LocaleHandler(locale))


@pytest.mark.parametrize(
    "condition",
    [
        'fixVersion = "0.327" AND (issuetype in (Story, Epic))',
        '(issuetype = Story AND fixVersion = "0.327")',
        'issuetype = Story AND fixVersion = "0.327" AND (labels = a OR labels = b)',
        "issuetype = Story AND NOT (issuetype = Bug OR labels = x)",
    ],
)
def test_a_type_clause_joined_by_and_still_says_what_the_query_selected_only(condition: str):
    note = _read(condition, "Features in 0.327")

    assert note.used
    assert note.others
