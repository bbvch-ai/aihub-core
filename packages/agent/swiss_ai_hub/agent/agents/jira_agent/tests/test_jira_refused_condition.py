"""Jira refuses a value it does not know. Written again without it, the condition would count the whole project."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import JiraAgileBench

NO_FIELD = "Field '{}' does not exist or you do not have permission to view it."
SPRINT_9 = "Sprint with name 'Sprint 9' does not exist or you do not have permission to view it."
MISSING_EQUALS = (
    "Error in the JQL Query: Expecting operator but got 'ENG'. The valid operators are '=', '!=', "
    "'<', '>', '<=', '>=', '~', '!~', 'IN', 'NOT IN', 'IS' and 'IS NOT'. (line 1, character 9)"
)
WRONG_SYNTAX = "Error in the JQL Query: Expecting either 'OR' or 'AND' but got '{}'. (line 1, character 17)"


def _unknown(value: str, field: str) -> str:
    return f"The value '{value}' does not exist for the field '{field}'."


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraAgileBench:
    bench = JiraAgileBench(monkeypatch)
    bench.fill()
    return bench


async def _asked(bench: JiraAgileBench, refused: str, problem: str, then: str) -> str:
    """The model writes the refused condition and, if asked again, one that Jira accepts."""
    await bench.ask("How many are there?")
    bench.jira._unknown_values = lambda jql: [problem] if problem and refused in jql else []
    bench.writes(refused, then)
    return await bench.call("count_tickets", request="the tickets asked for")


@pytest.mark.parametrize("then", ["", "type = Bug", "sprint is not EMPTY"])
@pytest.mark.parametrize(
    ("condition", "problem"),
    [
        ('sprint = "Sprint 9"', SPRINT_9),
        ('sprint in ("Sprint A", "Sprint 9")', SPRINT_9),
        ('component = "Login"', _unknown("Login", "component")),
        ("priority = Huge", _unknown("Huge", "priority")),
        ('status = "Shipped" AND type = Bug', _unknown("Shipped", "status")),
        ("severity = High", NO_FIELD.format("severity")),
    ],
)
@pytest.mark.asyncio
async def test_no_other_tickets_are_counted_instead(bench: JiraAgileBench, condition: str, problem: str, then: str):
    text = await _asked(bench, condition, problem, then)

    assert text == f"Nothing was selected. Jira said: {problem}"
    record = (await bench.records())[-1]
    assert (record.failure, record.found, record.sentence) == (RefusalReason.UNKNOWN_VALUE, False, "")


@pytest.mark.parametrize(
    ("condition", "problem"),
    [
        ("sprint = Sprint A", WRONG_SYNTAX.format("A")),
        ("project ENG AND type = Bug", MISSING_EQUALS),
        ("project ENG AND type = Bug", "Fehler in der JQL-Anfrage: 'ENG' statt Operator. (Zeile 1, Zeichen 9)."),
        ("(sprint = 1", "Error in the JQL Query: The query is not complete."),
        ('sprint ~ "Sprint A"', "The operator '~' is not supported by the 'sprint' field."),
    ],
)
@pytest.mark.asyncio
async def test_what_is_only_written_wrongly_is_corrected(bench: JiraAgileBench, condition: str, problem: str):
    text = await _asked(bench, condition, problem, 'sprint = "Sprint A"')

    assert "Total: 2 tickets." in text


@pytest.mark.asyncio
async def test_a_version_of_another_project_is_not_replaced(bench: JiraAgileBench):
    """Jira accepts it, as the account sees that project."""
    text = await _asked(bench, 'affectedVersion = "9.9"', "", "")

    assert text.startswith("Version 9.9 does not exist in ")


@pytest.mark.parametrize(
    ("condition", "problem"),
    [
        ('component = "Login"', "La valeur «\u00a0Login\u00a0» n'existe pas pour le champ «\u00a0component\u00a0»."),
        ('component = "Login"', "L’option ‘Login’ n’existe pas pour le champ ‘component’."),
        ('component = "Login"', "Der Wert „Login“ ist für das Feld „component“ nicht vorhanden."),
        ('component = "Login"', "Im Feld 'component' gibt es den Wert 'Login' nicht."),
        ('component = "O\'Neil"', _unknown("O'Neil", "component")),
        ('"Story Size" is EMPTY', NO_FIELD.format("Story Size")),
    ],
)
def test_the_language_and_the_quotes_do_not_matter(condition: str, problem: str):
    with pytest.raises(JiraCallRefusedError, match="Nothing was selected. Jira said: "):
        JiraConditionCheck.refuse_unknown(condition, [problem])


def test_a_longer_name_is_another_one():
    JiraConditionCheck.refuse_unknown("component = Log", [_unknown("Login", "component")])
