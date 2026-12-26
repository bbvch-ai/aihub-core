"""A profile whose fixed filter leaves only finished, open, resolved or unresolved tickets, asked for the others: "0
tickets" would say that there are none, which nobody can tell there."""

from typing import Any

import pytest
from swiss_ai_hub.core.events.agent import LLMStopEvent, RefusalReason, RefusalStopEvent, ResponseSchema

from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import JiraAgileBench
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_loop_bench import JiraLoopBench

pytestmark = pytest.mark.asyncio
DONE, OPEN = "statusCategory = Done", "statusCategory != Done"
RESOLVED, UNRESOLVED = "resolution is not EMPTY", "resolution is EMPTY"
NOTE = "Whether there are open tickets cannot be told here: this assistant sees only finished tickets."
JAN = {"accountId": "a-2", "displayName": "Jan Test"}


async def _run(bench: JiraLoopBench, condition: str, text: str = "I cannot tell.", **arguments: Any) -> Any:
    bench.writes(condition)
    bench.turn_of([("count_tickets", {"request": "tickets", **arguments})], text)
    return await bench.run("How many?")


@pytest.mark.parametrize(
    ("profile_filter", "condition", "unseen", "seen"),
    [
        (DONE, OPEN, "open", "finished"),
        (DONE, UNRESOLVED, "unresolved", "finished"),
        (OPEN, DONE, "finished", "open"),
        (OPEN, RESOLVED, "resolved", "open"),
        (RESOLVED, OPEN, "open", "resolved"),
        (RESOLVED, UNRESOLVED, "unresolved", "resolved"),
        (UNRESOLVED, DONE, "finished", "unresolved"),
        (UNRESOLVED, RESOLVED, "resolved", "unresolved"),
        (RESOLVED, "status = Done AND resolution is EMPTY", "unresolved", "resolved"),
    ],
)
async def test_the_other_side_is_refused(
    monkeypatch: pytest.MonkeyPatch, profile_filter: str, condition: str, unseen: str, seen: str
):
    bench = JiraLoopBench(monkeypatch, mandatory_filter=profile_filter)

    stop = await _run(bench, condition)

    assert isinstance(stop, RefusalStopEvent)
    assert stop.reason == RefusalReason.OUT_OF_SCOPE
    assert bench.text_of(stop) == "I cannot tell."
    assert stop.notes == [
        f"Whether there are {unseen} tickets cannot be told here: this assistant sees only {seen} tickets."
    ]
    assert f"only {seen} tickets are visible to this profile" in bench.model.decisions[-1][-1].content


@pytest.mark.parametrize(
    ("profile_filter", "condition"),
    [
        (RESOLVED, f"{OPEN} AND {RESOLVED}"),
        (DONE, f"{DONE} AND {UNRESOLVED}"),
        (DONE, "type = Bug"),
        ("type = Bug", OPEN),
        ("", OPEN),
    ],
)
async def test_a_zero_that_is_true_stays_one(monkeypatch: pytest.MonkeyPatch, profile_filter: str, condition: str):
    stop = await _run(JiraLoopBench(monkeypatch, mandatory_filter=profile_filter), condition)

    assert stop.reason == RefusalReason.NO_MATCHES
    assert not any("cannot be told" in note for note in stop.notes)


async def test_open_tickets_that_are_resolved_are_counted(monkeypatch: pytest.MonkeyPatch):
    bench = JiraAgileBench(monkeypatch, mandatory_filter=RESOLVED)
    bench.add("ENG-1")

    assert "Total: 1 ticket." in await bench.asked(OPEN)
    assert (await bench.records())[-1].unseen is None


class TestOfOnePerson:
    async def test_status_against_status_is_refused_without_a_search(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, mandatory_filter=DONE)
        bench.jira.add_issue("ENG-1", status={"name": "Done"}, assignee=JAN)

        stop = await _run(bench, OPEN, assignee="Jan")

        assert (stop.reason, stop.notes) == (RefusalReason.OUT_OF_SCOPE, [NOTE])
        assert bench.jira.sent_jql() == []

    async def test_no_ticket_of_that_person_is_nothing_found(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, mandatory_filter=RESOLVED)
        bench.jira.people = [JAN]

        stop = await _run(bench, OPEN, assignee="Jan")

        assert stop.reason == RefusalReason.OUT_OF_SCOPE
        assert stop.notes == [NOTE.replace("finished", "resolved")]

    async def test_people_there_are_none_of_that_name_among(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, mandatory_filter=RESOLVED)
        bench.jira.add_issue("ENG-1", assignee=JAN)

        stop = await _run(bench, OPEN, assignee="Zoe")

        assert stop.reason == RefusalReason.UNKNOWN_VALUE


class TestWhatIsSaid:
    @pytest.fixture
    def bench(self, monkeypatch: pytest.MonkeyPatch) -> JiraLoopBench:
        return JiraLoopBench(monkeypatch, mandatory_filter=DONE)

    async def test_the_sentence_once_without_words_of_the_model(self, bench: JiraLoopBench):
        bench.model.finish_reason = "length"

        stop = await _run(bench, OPEN, text="")

        assert bench.text_of(stop) == NOTE
        assert stop.notes == []

    async def test_once_for_two_calls_and_below_an_answer(self, bench: JiraLoopBench):
        bench.jira.add_issue("ENG-1", status={"name": "Done"})
        bench.writes(OPEN, OPEN, "")
        ask = ("count_tickets", {"request": "tickets"})
        bench.turn_of([ask], [ask], [ask], "One is done.")

        stop = await bench.run("How many are open, how many done?")

        assert isinstance(stop, LLMStopEvent)
        assert stop.notes == [NOTE]

    async def test_for_typed_jql(self, bench: JiraLoopBench):
        bench.turn_of([("count_tickets", {"typed_jql": "JQL-1"})], "I cannot tell.")

        stop = await bench.run(f"How many match {OPEN}?")

        assert (stop.reason, stop.notes) == (RefusalReason.OUT_OF_SCOPE, [NOTE])

    async def test_for_a_caller_that_asks_for_json(self, bench: JiraLoopBench):
        """0 in its JSON would say that there are none."""
        bench.schema = ResponseSchema(name="count", schema={"type": "object"})

        stop = await _run(bench, OPEN, text='{"tickets": 0}')

        assert stop.reason == RefusalReason.OUT_OF_SCOPE

    @pytest.mark.parametrize(
        ("locale", "sentence"),
        [
            (
                "de",
                "Ob es offene Tickets gibt, lässt sich hier nicht sagen: Dieser Assistent sieht nur erledigte Tickets.",
            ),
            (
                "fr",
                "Impossible de dire ici s'il existe des tickets ouverts : cet assistant ne voit que des tickets "
                "terminés.",
            ),
            ("it", "Qui non si può dire se ci siano ticket aperti: questo assistente vede solo ticket completati."),
        ],
    )
    async def test_in_the_language_of_the_user(self, bench: JiraLoopBench, locale: str, sentence: str):
        bench.locale = locale

        assert (await _run(bench, OPEN)).notes == [sentence]
