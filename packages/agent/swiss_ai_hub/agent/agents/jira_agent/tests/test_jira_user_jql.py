"""JQL the user typed: found only as a whole, hidden from the model, run character for character and put back."""

import json

import pytest

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_user_jql import JiraUserJql

TYPED = 'project = ENG AND text ~ "log in"'


def _read(*messages: str, refused: tuple[str, ...] = ()) -> JiraUserJql:
    return JiraUserJql.of(messages, refused)


def _shown(typed: JiraUserJql, message: str) -> str:
    """Without the explanation of the placeholders below it."""
    return typed.hidden_in_message(message).split("\n\n[JQL-")[0]


@pytest.mark.parametrize(
    ("message", "conditions"),
    [
        (f"{TYPED} how many?", [TYPED]),
        (f"{TYPED}: how many?", [TYPED]),
        (f"How many match {TYPED}?", [TYPED]),
        ("How many tickets in project = ENG AND status = Done?", ["project = ENG AND status = Done"]),
        ("Count project = ENG AND status = Done and tell me", ["project = ENG AND status = Done"]),
        ("project = ENG AND status = Done\nHow many are these?", ["project = ENG AND status = Done"]),
        ("project = ENG\n  AND status = Done", ["project = ENG\n  AND status = Done"]),
        ('Count "project = ENG AND status = Done" please', ["project = ENG AND status = Done"]),
        ("Count 'project = ENG' please", ["project = ENG"]),
        ("Count “project = ENG” please", ["project = ENG"]),
        (f"Count `{TYPED}` please", [TYPED]),
        (f"```\n{TYPED}\n```", [TYPED]),
        ('Compare "project = ENG" and "project = SD"', ["project = ENG", "project = SD"]),
        ("project = ENG or project = SD", ["project = ENG or project = SD"]),
        (
            'labels in (a, "b c") AND created >= startOfYear(-1) ok',
            ['labels in (a, "b c") AND created >= startOfYear(-1)'],
        ),
        ('issue in linkedIssues("ENG-1")', ['issue in linkedIssues("ENG-1")']),
        (
            "(project = ENG OR project = SD) AND NOT (status = Done)",
            ["(project = ENG OR project = SD) AND NOT (status = Done)"],
        ),
        (
            "project = ENG && !(status = Done || priority = High)",
            ["project = ENG && !(status = Done || priority = High)"],
        ),
        ("assignee is EMPTY AND project = ENG", ["assignee is EMPTY AND project = ENG"]),
        ('status was Done BY "Anna Meier" AND project = ENG', ['status was Done BY "Anna Meier" AND project = ENG']),
        ("status changed after -7d AND project = ENG", ["status changed after -7d AND project = ENG"]),
        ('cf[10016] > 5 and "Story point estimate" >= 8', ['cf[10016] > 5 and "Story point estimate" >= 8']),
        ("created >= -7d.", ["created >= -7d"]),
        ("Look at the release and project = ENG AND status = Done", ["project = ENG AND status = Done"]),
        ("How many are urgent and status = Done?", ["status = Done"]),
        ("Count the bugs or project = ENG", ["project = ENG"]),
        ("We looked for text ~ memory leak. And project = ENG?", ["project = ENG"]),
        ("status CHANGED TO Done AFTER -7d", ["status CHANGED TO Done AFTER -7d"]),
        ("status WAS Done", ["status WAS Done"]),
    ],
)
def test_jql_is_found_wherever_it_stands(message: str, conditions: list[str]):
    assert JiraUserJql.candidates([message]) == conditions


@pytest.mark.parametrize(
    "message",
    [
        "tickets with text ~ memory leak",
        "text ~ memory leak AND project = ENG",
        "type = Bug or Story",
        "type = Bug or Story AND project = ENG",
        "project = ENG AND status in (In Progress, Done)",
        "status in (In Progress, Done) AND project = ENG",
        "text ~ memory leak AND project = ENG AND type = Bug",
        "text ~ memory leak\nAND project = ENG",
        "assignee is EMTPY AND project = ENG",
        "status changed to Done",
        "project = ENG AND summary ~",
        "created >= startOfDay( (x) and more",
        "status = (Done was Open",
        "assignee = O'Brien",
        "component = R&D",
        "labels = a,b",
        "project = ENG) OR (project = SD",
        "(project = ENG OR project = SD",
        "Which tickets are in progress and not assigned?",
        "The ticket was closed, why?",
        "The list is empty, why?",
        "Compare 2.6.25 and 2.6.28: more bugs?",
        "How many bugs (all of them) are open?",
        "see https://jira.example.com/issues/?jql=project=ENG&page=2",
        "",
    ],
)
def test_nothing_is_cut_short_to_make_it_jql(message: str):
    assert JiraUserJql.candidates([message]) == []
    assert _read(message).hidden_in_message(message) == message


@pytest.mark.parametrize("message", ["(" * 5000 + "a = 1", "not " * 5000, '"' * 5001, "a and " * 5000])
def test_a_message_made_to_be_hard_to_read_is_ordinary_text(message: str):
    assert JiraUserJql.candidates([message]) == []


def test_and_are_open_after_it_stays_text():
    message = "Which match project = ENG AND type = Bug and are open?"

    assert _shown(_read(message), message) == "Which match [JQL-1] and are open?"


def test_order_by_is_left_out_with_a_note_but_kept_inside_quotes():
    message = 'text ~ "please ORDER BY date" ORDER BY updated DESC, key ASC, which are new?'
    typed = _read(message)

    assert typed.conditions == {"JQL-1": 'text ~ "please ORDER BY date"'}
    assert typed.sorted_by_user == ["JQL-1"]
    assert _shown(typed, message) == "[JQL-1], which are new?"


def test_text_jira_refuses_stays_text_and_is_not_tried_shorter():
    message = f"{TYPED} AND nofield = 3?"
    whole = f"{TYPED} AND nofield = 3"

    assert JiraUserJql.candidates([message]) == [whole]
    typed = _read(message, refused=(whole,))
    assert (typed.conditions, typed.not_accepted) == ({}, [whole])
    assert typed.hidden_in_message(message) == message


def test_names_stay_the_same_over_a_conversation():
    first = "project = ENG?"

    assert _read(first).conditions == {"JQL-1": "project = ENG"}
    typed = _read(
        first, "nofield = 1?", "Now status = Done, then: project = ENG ORDER BY key", refused=("nofield = 1",)
    )
    assert typed.conditions == {"JQL-1": "project = ENG", "JQL-2": "status = Done"}
    assert typed.current == ["JQL-2", "JQL-1"]
    assert typed.sorted_by_user == ["JQL-1"]
    assert typed.not_accepted == []
    assert typed.unused({"JQL-1"}) == ["JQL-2"]


def test_the_model_is_told_what_the_placeholder_stands_for():
    assert _read(TYPED).hidden_in_message(TYPED) == (
        f"[JQL-1]\n\n[JQL-1] stands for this condition the user typed: {TYPED}\n"
        'To use it, give typed_jql="JQL-1"; it then runs exactly as typed.'
    )


def test_a_message_reads_the_same_on_every_later_turn():
    first, second = "project = ENG", "Now: status = Done"
    both = _read(first, second)

    assert both.hidden_in_message(first) == _read(first).hidden_in_message(first)
    assert "[JQL-1]" not in both.hidden_in_message(second)
    assert "[JQL-2] stands for this condition the user typed: status = Done" in both.hidden_in_message(second)


@pytest.mark.parametrize("name", ["JQL-1", "[JQL-1]", " jql-1 "])
def test_a_call_gets_the_condition_character_for_character(name: str):
    message = 'project  =  ENG and Text ~ "Log \\"in\\""'

    assert _read(message).condition_for(name, "") == message
    assert _read(message).condition_for(name, "only bugs") == message


def test_beside_typed_jql_a_request_narrows():
    assert JiraUserJql.narrowed(TYPED, "") == TYPED
    assert JiraUserJql.narrowed(TYPED, "type = Bug") == f"({TYPED}) AND (type = Bug)"
    assert JiraUserJql.narrowed(None, "type = Bug") == "type = Bug"
    assert JiraUserJql.narrowed(None, " ") == ""


@pytest.mark.parametrize("request_", ["[JQL-1] or stories", "or stories", "Not the bugs", "except bugs", "JQL-1"])
def test_a_request_that_would_widen_is_refused(request_: str):
    with pytest.raises(JiraCallRefusedError, match="can only narrow the selection"):
        _read(TYPED).condition_for("JQL-1", request_)


def test_a_request_may_begin_with_a_word_that_only_starts_like_one():
    assert _read(TYPED).condition_for("JQL-1", "orders and notifications") == TYPED


def test_other_misuse_is_refused_with_the_way_out():
    with pytest.raises(JiraCallRefusedError, match="goes into typed_jql"):
        _read(TYPED).condition_for(None, "[JQL-1] and only bugs")
    with pytest.raises(JiraCallRefusedError, match="there is no JQL-1, JQL-2. typed_jql can be: JQL-1. One per call"):
        _read(TYPED).condition_for("JQL-1, JQL-2", "")
    with pytest.raises(JiraCallRefusedError, match="holds no JQL"):
        _read("How many bugs?").condition_for("JQL-1", "")
    assert _read(TYPED).condition_for("", "only bugs") is None


@pytest.mark.parametrize("answer", ["17 tickets match [JQL-1].", "17 tickets match JQL-1."])
def test_the_typed_text_comes_back_and_goes_again(answer: str):
    typed = _read(TYPED)
    shown = typed.put_back(answer)

    assert shown == f"17 tickets match {TYPED}."
    assert typed.hidden_in_answer(shown) == "17 tickets match [JQL-1]."


def test_in_json_the_typed_text_is_escaped():
    typed = _read(TYPED)
    shown = typed.put_back('{"condition": "[JQL-1]", "count": 17}', as_json=True)

    assert json.loads(shown) == {"condition": TYPED, "count": 17}
    assert typed.hidden_in_answer(shown) == '{"condition": "[JQL-1]", "count": 17}'


def test_names_that_stand_for_nothing_and_longer_ones_are_left_alone():
    typed = _read(TYPED)

    assert typed.put_back("[JQL-2], JQL-10 and MYJQL-1") == "[JQL-2], JQL-10 and MYJQL-1"
    assert typed.texts_to_put_back() == {"[JQL-1]": TYPED, "JQL-1": TYPED}
    assert typed.texts_to_put_back(as_json=True)["[JQL-1]"] == TYPED.replace('"', '\\"')


def test_the_longer_of_two_conditions_is_hidden_first():
    typed = _read("status = Done", "project = ENG AND status = Done")

    assert typed.hidden_in_answer("project = ENG AND status = Done, not status = Doneish") == (
        "[JQL-2], not status = Doneish"
    )
