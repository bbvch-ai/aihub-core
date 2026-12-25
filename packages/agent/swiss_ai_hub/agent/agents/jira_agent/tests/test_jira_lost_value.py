"""Jira refuses a value and the query model writes the condition again without it: the count was over the whole project
and nothing said so."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_refused_value import JiraRefusedValue
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import JiraAgileBench

GONE = "'{}' does not exist or you do not have permission to view it."
SPRINT_9 = f"Sprint with name {GONE.format('Sprint 9')}"
OPTION_HIGH = "The option 'High' for field 'severity' does not exist."
START_OF_WEEK = "Function 'startOfWeek' expected between '0' and '1' arguments but received '2'."
AND_SO = "and without it other tickets would be counted than asked for."


def _unknown(value: str, field: str) -> str:
    return f"The value '{value}' does not exist for the field '{field}'."


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraAgileBench:
    bench = JiraAgileBench(monkeypatch)
    bench.fill()
    return bench


async def _asked(bench: JiraAgileBench, question: str, *steps: tuple[str, str]) -> str:
    """Each condition the model writes with what Jira says against it; it accepts the last."""
    await bench.ask(question)
    refused = {condition: problem for condition, problem in steps if problem}
    bench.jira._unknown_values = lambda jql: [
        problem for condition, problem in refused.items() if f"({condition})" in jql or condition == jql
    ]
    bench.writes(*(condition for condition, _ in steps))
    return await bench.call("count_tickets", request=question)


@pytest.mark.parametrize(
    ("condition", "problem", "accepted"),
    [
        ('sprint = "Sprint 9"', SPRINT_9, ""),
        ('type = Bug AND sprint = "Sprint 9"', SPRINT_9, "type = Bug"),
        ('cf[10020] = "Sprint 9"', SPRINT_9, "type = Bug"),
        ('issuetype = "Defect"', _unknown("Defect", "issuetype"), ""),
        ('status = "Shipped" AND statusCategory = Done', _unknown("Shipped", "status"), "type = Bug"),
        ('component = "Login"', "La valeur « Login » n’existe pas pour le champ « component ».", ""),
        (
            'component = "Login"',
            "La valeur «\u00a0Login\u00a0» n'existe pas pour le champ «\u00a0component\u00a0».",
            "",
        ),
        ('component = "Login"', "Der Wert „Login“ ist für das Feld „component“ nicht vorhanden.", ""),
        ('component = "Login"', "The value ‘Login’ does not exist for the field ‘component’.", ""),
        ('"Story Size" is EMPTY', "Le champ « Story Size » n'existe pas.", ""),
        ('component = "O\'Neil"', _unknown("O'Neil", "component"), ""),
        ('component = "Login" OR type = Bug', _unknown("Login", "component"), "type = Bug"),
        ('component != "Login"', _unknown("Login", "component"), ""),
        ('NOT priority = "Huge"', _unknown("Huge", "priority"), ""),
        ('fixVersion = "9.9"', _unknown("9.9", "fixVersion"), ""),
        ('"Effort" = "Huge"', "The option 'Huge' for field 'Effort' does not exist.", ""),
        ('status = "Shipped"', "Der Wert 'Shipped' ist für das Feld 'status' nicht vorhanden.", ""),
        ("sprint in lateSprints()", "Unable to find JQL function 'lateSprints()'.", ""),
        ("flagged is not EMPTY", f"Field {GONE.format('flagged')}", ""),
        ("severity = High AND type = Bug", f"Field {GONE.format('severity')}", "type = Bug"),
    ],
)
def test_nothing_took_its_place(condition: str, problem: str, accepted: str):
    [refused] = JiraRefusedValue.all_in(condition, [problem])

    assert refused.is_lost_in(accepted)


@pytest.mark.parametrize(
    ("condition", "problem", "accepted"),
    [
        ('sprint = "Sprint 9"', SPRINT_9, 'sprint = "ENG Sprint 9"'),
        ('sprint = "Sprint 9"', SPRINT_9, "sprint in openSprints()"),
        ('issuetype = "Defect" AND issuetype != Epic', _unknown("Defect", "issuetype"), "type = Bug AND type != Epic"),
        ('status = "Closed"', _unknown("Closed", "status"), "statusCategory = Done"),
        ('component = "login"', _unknown("login", "component"), 'labels = "login"'),
        ("severity = High", f"Field {GONE.format('severity')}", "priority = High"),
        ("epic is EMPTY", f"Field {GONE.format('epic')}", "parent is EMPTY"),
        ("epic = Login", f"Field {GONE.format('epic')}", 'parent = "ENG-1"'),
        ("status ~ Done", "The operator '~' is not supported by the 'status' field.", "status = Done"),
    ],
)
def test_something_did(condition: str, problem: str, accepted: str):
    refused = JiraRefusedValue.all_in(condition, [problem])

    assert refused
    assert not any(value.is_lost_in(accepted) for value in refused)


@pytest.mark.parametrize(
    ("condition", "problem", "accepted", "kept"),
    [
        ('sprint = "Sprint 9"', SPRINT_9, 'sprint = "ENG Sprint 9"', False),
        ('sprint = "Sprint 9"', SPRINT_9, 'sprint in ("sprint  9", "Sprint 8")', True),
        ("sprint = Sprint 9", "Expecting either 'OR' or 'AND' but got '9'.", 'sprint = "Sprint 9"', True),
        ("severity = Very High", "Expecting either 'OR' or 'AND' but got 'High'.", 'severity = "High"', False),
        ("status was In Progress", "Expecting 'AND' but got 'Progress'.", 'status was "In Progress"', True),
        ("severity = High", OPTION_HIGH, 'severity = "Very High"', False),
        ("severity = High", OPTION_HIGH, 'severity != "High"', False),
        ("severity = High", OPTION_HIGH, 'priority = "High"', False),
        ('component = "Login"', _unknown("Login", "component"), 'component = "Login Page"', False),
        ('component = "Login (old)"', _unknown("Login (old)", "component"), "component = Login", False),
        ('component = "C++"', _unknown("C++", "component"), 'component = "C#"', False),
        ("points = -5", _unknown("-5", "points"), "points = 5", False),
        ('sprint = "Sprint 9 (closed)"', SPRINT_9.replace("9", "9 (closed)"), 'sprint = "sprint 9"', True),
        ('sprint = "Sprint 9"', SPRINT_9, 'sprint = "Sprint 90"', False),
        ('sprint = "Sprint 9"', SPRINT_9, "sprint is not EMPTY", False),
        ('status = "In-Progress"', _unknown("In-Progress", "status"), 'status = "In Progress"', True),
        ("status ~ Done", "The operator '~' is not supported by the 'status' field.", "status = Done", True),
        ("severity = High", f"Field {GONE.format('severity')}", "priority = High", True),
        ("severity in (High, Low)", f"Field {GONE.format('severity')}", "priority = High", False),
        ("severity = High", f"Field {GONE.format('severity')}", "priority != High", False),
        ("effort > 5", f"Field {GONE.format('effort')}", "cf[10046] > 5", True),
        ("effort > 5", f"Field {GONE.format('effort')}", "cf[10046] < 5", False),
        ("epic is EMPTY", f"Field {GONE.format('epic')}", "parent is not EMPTY", False),
        ("created >= startOfWeek(-1, 2)", START_OF_WEEK, "created >= startOfWeek()", False),
        ("created >= startOfWeek(-1)", START_OF_WEEK, 'created >= startOfWeek("-1")', True),
        (
            "severity = High AND priority = High",
            f"Field {GONE.format('severity')}",
            "priority = High AND project = ENG",
            False,
        ),
        ("epic is EMPTY", f"Field {GONE.format('epic')}", "parent is EMPTY", True),
        ("flagged is not EMPTY", f"Field {GONE.format('flagged')}", "sprint is not EMPTY", False),
    ],
)
def test_what_is_only_written_in_another_way(condition: str, problem: str, accepted: str, kept: bool):
    [refused] = JiraRefusedValue.all_in(condition, [problem])

    assert refused.is_kept_in(accepted) is kept


def test_only_what_jira_names_is_refused():
    condition = 'labels = "Sprint 9" AND sprint = "Sprint 9" AND component = Web'

    assert JiraRefusedValue.all_in(condition, ["Error in the JQL Query: Expecting operator."]) == []
    [refused] = JiraRefusedValue.all_in('type = Bug AND sprint = "Sprint 9"', [SPRINT_9])
    assert (refused.clause.field, refused.value) == ("sprint", "Sprint 9")
    [refused] = JiraRefusedValue.all_in(condition, ["The value 'Sprint 9' does not exist for the field 'sprint'."])
    assert refused.clause.field == "sprint"


@pytest.mark.asyncio
class TestACall:
    async def test_ends_with_the_values_there_are(self, bench: JiraAgileBench):
        text = await _asked(bench, "How many in Sprint 9?", ('sprint = "Sprint 9"', SPRINT_9), ("", ""))

        assert text == (
            f'Nothing was selected: Jira did not accept sprint "Sprint 9", {AND_SO} Values in the tickets this profile '
            "sees: Sprint B (running), Sprint A (closed). Call again with a value there is, or tell the user."
        )
        record = (await bench.records())[-1]
        assert (record.failure, record.always_said) == (RefusalReason.UNKNOWN_VALUE, True)
        assert record.sentence == (
            'Jira did not accept the sprint "Sprint 9". In the tickets I see, there are: Sprint B (running), Sprint A '
            "(closed)."
        )

    @pytest.mark.parametrize(
        ("condition", "field", "values"),
        [
            ('issuetype = "Defect"', "issuetype", 'type "Defect"|Story'),
            ('status = "Defect"', "status", 'status "Defect"|To Do, Done'),
            ('component = "Defect"', "component", 'component "Defect"|Web, App'),
        ],
    )
    async def test_of_every_kind(self, bench: JiraAgileBench, condition: str, field: str, values: str):
        bench.add("ENG-7", components=[{"name": "Web"}])
        bench.add("ENG-8", components=[{"name": "Web"}, {"name": "App"}])
        name, there = values.split("|")

        text = await _asked(bench, "Anything", (condition, _unknown("Defect", field)), ("", ""))

        assert text.startswith(f"Nothing was selected: Jira did not accept {name}, {AND_SO}")
        assert f"sees: {there}. " in text

    async def test_no_values_outside_the_filter_and_none_above_the_limit(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, mandatory_filter='labels = "public"')
        for number in range(1, 13):
            sprint = {"id": number, "name": f"Sprint {number:02}", "state": "future"}
            bench.add(f"ENG-{number}", sprint, labels=["public"])
        bench.add("ENG-20", {"id": 99, "name": "Secret", "state": "active"})
        steps = (('sprint = "Sprint 9"', SPRINT_9), ("", ""))

        many = await _asked(bench, "Sprint 9?", *steps)
        monkeypatch.setattr(JiraTicketSelection, "MOST_TICKETS", 3)
        none = await _asked(bench, "Sprint 9?", *steps)

        assert "Secret" not in many
        assert "Sprint 10 (future) (+2). To see them all, call count_tickets with group_by sprint." in many
        assert f"{AND_SO} To see them all, call count_tickets with group_by sprint." in none

    async def test_also_when_it_is_left_out_later(self, bench: JiraAgileBench):
        again = 'sprint = "Sprint 9."'

        text = await _asked(
            bench, "Sprint 9?", ('sprint = "Sprint 9"', SPRINT_9), (again, SPRINT_9.replace("9", "9.")), ("", "")
        )

        assert text.startswith('Nothing was selected: Jira did not accept sprint "Sprint 9"')

    async def test_a_field_jira_does_not_know(self, bench: JiraAgileBench):
        text = await _asked(bench, "Flagged?", ("flagged is not EMPTY", f"Field {GONE.format('flagged')}"), ("", ""))

        assert text.startswith(f"Nothing was selected: Jira did not accept the condition on flagged, {AND_SO} Call")
        assert (await bench.records())[-1].sentence == "Jira did not accept the condition on the field flagged."

    async def test_another_spelling_is_used_and_the_user_told(self, bench: JiraAgileBench):
        text = await _asked(
            bench, "How many in sprint 9?", ('sprint = "Sprint 9"', SPRINT_9), ('sprint = "Sprint A"', "")
        )

        assert "Total: 2 tickets." in text
        [note] = (await bench.records())[-1].notes
        assert (note.kind, note.values, note.used) == ("value_replaced", ["Sprint 9"], ["Sprint A"])

    @pytest.mark.parametrize(
        ("condition", "problem", "accepted", "told"),
        [
            ('sprint = "Sprint 9"', SPRINT_9, "sprint is not EMPTY", 'the sprint "Sprint 9"'),
            ('sprint = "Sprint 9"', SPRINT_9, "sprint in openSprints()", 'the sprint "Sprint 9"'),
            ('sprint = "Sprint 9"', SPRINT_9, 'sprint != "Sprint A" OR sprint is EMPTY', 'the sprint "Sprint 9"'),
            ('sprint in ("Sprint A", "Sprint 9")', SPRINT_9, 'sprint = "Sprint A"', 'the sprint "Sprint 9"'),
            ("status in (Done, Closed)", _unknown("Closed", "status"), "status = Done", 'the status "Closed"'),
            ("priority = High", _unknown("High", "priority"), 'priority = "Very High"', 'the priority "High"'),
            (
                'component = "Login"',
                "Der Wert 'Login' existiert nicht für das Feld 'component'.",
                'labels = "Login"',
                'the component "Login"',
            ),
            ("status = Closed", _unknown("Closed", "status"), "statusCategory = Done", 'the status "Closed"'),
            (
                "flagged is not EMPTY",
                f"Field {GONE.format('flagged')}",
                "statusCategory != Done",
                "the condition on the field flagged",
            ),
        ],
    )
    async def test_the_user_reads_what_was_replaced(
        self, bench: JiraAgileBench, condition: str, problem: str, accepted: str, told: str
    ):
        """The question does not have the value as the model wrote it, so no other note says it."""
        text = await _asked(bench, "How many are there?", (condition, problem), (accepted, ""))

        assert "Total: " in text
        assert f"Note: Jira did not accept {told}." in text
        assert (await bench.records())[-1].told == [f"Jira did not accept {told}."]

    @pytest.mark.parametrize(
        ("condition", "problem", "accepted"),
        [
            ("status ~ Done", "The operator '~' is not supported by the 'status' field.", "status = Done"),
            ("epic is EMPTY", f"Field {GONE.format('epic')}", "parent is EMPTY"),
            ("sprint = Sprint A", "Expecting either 'OR' or 'AND' but got 'A'.", 'sprint = "Sprint A"'),
            ('sprint = "Sprint A (closed)"', SPRINT_9.replace("9", "A (closed)"), 'sprint = "Sprint A"'),
        ],
    )
    async def test_a_right_correction_stays_silent(
        self, bench: JiraAgileBench, condition: str, problem: str, accepted: str
    ):
        text = await _asked(bench, "How many are in Sprint A?", (condition, problem), (accepted, ""))

        record = (await bench.records())[-1]
        assert "Total: " in text
        assert (record.told, record.notes) == ([], [])

    async def test_one_sentence_is_enough(self, bench: JiraAgileBench):
        steps = (('sprint in ("Sprint A", "Sprint 9")', SPRINT_9), ('sprint = "Sprint A"', ""))

        await _asked(bench, "How many in Sprint A and Sprint 9?", *steps)

        record = (await bench.records())[-1]
        assert [note.kind for note in record.notes] == ["narrowed"]
        assert record.told == []
