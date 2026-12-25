"""Which sprint a name means. Jira finds every sprint whose name contains the text, so code settles it first."""

from typing import Any

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import JiraAgileBench

pytestmark = pytest.mark.asyncio


def _sprint(sprint_id: int, name: str, state: str = "closed") -> dict[str, Any]:
    return {"id": sprint_id, "name": name, "state": state}


ONE, TEN, TWELVE = _sprint(1001, "Sprint 1"), _sprint(1010, "Sprint 10"), _sprint(1012, "Sprint 12", "active")
ENG_ONE, ENG_TEN = _sprint(2001, "ENG Sprint 1"), _sprint(2010, "ENG Sprint 10")


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraAgileBench:
    return JiraAgileBench(monkeypatch)


def _fill(bench: JiraAgileBench) -> None:
    """Two tickets were in Sprint 1, one of them also in Sprint 10, and one never was in any."""
    bench.add("ENG-1", ONE, points=1, done=True)
    bench.add("ENG-2", ONE, TEN, points=2)
    bench.add("ENG-3", TEN, points=4)
    bench.add("ENG-4", TWELVE, points=8)
    bench.add("ENG-5", points=16)


async def _told(bench: JiraAgileBench) -> list[str]:
    return (await bench.records())[-1].told


class TestAWholeName:
    @pytest.mark.parametrize("name", ["Sprint 1", "sprint 1", " Sprint   1 "])
    async def test_only_its_own_tickets_everywhere(self, bench: JiraAgileBench, name: str):
        _fill(bench)
        condition = f'sprint = "{name}"'

        listed = await bench.asked(condition, "find_tickets")
        counted = await bench.asked(condition)
        summed = await bench.asked(condition, sum_of="story_points")
        grouped = await bench.asked(condition, group_by=["sprint"])

        assert listed[0].startswith("Tickets selected by: sprint = 1001. ")
        assert listed[1] == f"{' '.join(name.split())} means: Sprint 1 (closed)."
        assert [line.split(" | ")[0] for line in listed if line.startswith("ENG-")] == ["ENG-1", "ENG-2"]
        assert "Total: 2 tickets." in counted
        assert summed[-1].startswith("ENG, Story Points: 3 story points")
        assert grouped[-1] == "- Sprint 1 (closed): 2 tickets, 1 done, 1 not done"
        assert not any(line.startswith("Without a sprint") for line in grouped)
        assert await _told(bench) == []

    async def test_several_names_at_once(self, bench: JiraAgileBench):
        _fill(bench)

        lines = await bench.asked('sprint in ("Sprint 1", "Sprint 12") AND project = ENG', group_by=["sprint"])

        assert lines[0].startswith("Tickets selected by: sprint in (1001, 1012) AND project = ENG. ")
        assert lines[-2:] == [
            "- Sprint 12 (running): 1 ticket, 0 done, 1 not done",
            "- Sprint 1 (closed): 2 tickets, 1 done, 1 not done",
        ]

    async def test_the_small_search_loads_only_the_sprints(self, bench: JiraAgileBench):
        """Over all pages, within the projects."""
        for number in range(1, 61):
            bench.add(f"ENG-{number}", TEN)
        bench.add("ENG-61", ONE)

        assert "Total: 1 ticket." in await bench.asked('sprint = "Sprint 1"')

        assert bench.loaded_fields()[0] == {"customfield_10020"}
        assert 'project in ("ENG", "OPS") AND (cf[10020] = "Sprint 1")' in bench.jira.sent_jql()[0]

    async def test_refused_above_the_limit(self, bench: JiraAgileBench, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(JiraTicketSelection, "MOST_TICKETS", 3)
        _fill(bench)

        [refusal] = await bench.asked('sprint = "Sprint"')

        assert refusal.startswith(
            'Nothing was selected: more than 3 tickets are in sprints whose name contains "Sprint"'
        )
        assert (await bench.records())[-1].failure is RefusalReason.TOO_MANY_RESULTS


class TestWhereANameStands:
    @pytest.mark.parametrize(
        ("written", "run"),
        [
            ('type = Bug OR sprint = "Sprint 1"', "type = Bug OR sprint = 1001"),
            ('NOT (sprint in ("Sprint 1", openSprints()))', "NOT (sprint in (1001, openSprints()))"),
            ('cf[10020]="Sprint 1" AND labels = "Sprint 1"', 'cf[10020]=1001 AND labels = "Sprint 1"'),
            ('sprint != "Sprint 1"', "sprint != 1001"),
            ('sprint not in ("Sprint 1", "Sprint 12")', "sprint not in (1001, 1012)"),
            ('sprint = "Sprint 7"', 'sprint = "Sprint 7"'),
        ],
    )
    async def test_the_ids_take_its_place(self, bench: JiraAgileBench, written: str, run: str):
        _fill(bench)
        bench.jira.sprints_without_tickets.append(_sprint(1007, "Sprint 7"))

        assert (await bench.asked(written))[0].startswith(f"Tickets selected by: {run}. ")

    @pytest.mark.parametrize(
        ("written", "run"),
        [
            ('sprint = "Sprint 1"', "sprint in (1001, 3001)"),
            ('type = Bug OR NOT sprint="Sprint 1"', "type = Bug OR NOT sprint in (1001, 3001)"),
            ('sprint != "Sprint 1"', "sprint not in (1001, 3001)"),
            ('sprint in ("Sprint 1", "Sprint 12")', "sprint in (1001, 3001, 1012)"),
        ],
    )
    async def test_two_ids_of_one_name(self, bench: JiraAgileBench, written: str, run: str):
        _fill(bench)
        bench.add("OPS-1", _sprint(3001, "sprint 1"))

        assert (await bench.asked(written))[0].startswith(f"Tickets selected by: {run}. ")


class TestAPartOfAName:
    async def test_the_only_one_it_stands_on_its_own_in_is_used_and_the_user_told(self, bench: JiraAgileBench):
        bench.add("ENG-1", ENG_ONE)
        bench.add("ENG-2", ENG_TEN)

        lines = await bench.asked('sprint = "Sprint 1"', group_by=["sprint"])

        assert lines[1] == "Sprint 1 means: ENG Sprint 1 (closed)."
        assert lines[-1] == "- ENG Sprint 1 (closed): 1 ticket, 0 done, 1 not done"
        assert await _told(bench) == [
            'I see no ticket in a sprint called exactly "Sprint 1", so I took "ENG Sprint 1".'
        ]

    @pytest.mark.parametrize(
        ("sprints", "named"),
        [
            ([TEN], "Sprint 10"),
            ([TEN, ENG_TEN], "ENG Sprint 10, Sprint 10"),
            ([ENG_ONE, ENG_TEN, _sprint(2002, "OPS Sprint 1")], "OPS Sprint 1, ENG Sprint 1"),
            ([_sprint(2003, "MySprint 1")], "MySprint 1"),
        ],
        ids=["only a longer number", "two longer numbers", "two that fit", "within a word"],
    )
    async def test_refused_with_the_names_when_it_is_not_clear(
        self, bench: JiraAgileBench, sprints: list[dict[str, Any]], named: str
    ):
        for number, sprint in enumerate(sprints, start=1):
            bench.add(f"ENG-{number}", sprint)

        [refusal] = await bench.asked('sprint = "Sprint 1"', sum_of="story_points")

        assert refusal == (
            'Nothing was selected: no ticket is visible in a sprint called exactly "Sprint 1", and it is not clear '
            f"which one is meant. Sprints with this text in their name: {named}. Call again with one of these names in "
            "full, or ask the user which one they mean."
        )
        record = (await bench.records())[-1]
        assert record.failure is RefusalReason.UNKNOWN_VALUE
        assert record.sentence == (
            f'I cannot tell which sprint "Sprint 1" means. Sprints with this text in their name: {named}. Please give '
            "the whole name."
        )

    async def test_at_most_ten_names(self, bench: JiraAgileBench):
        for number in range(10, 23):
            bench.add(f"ENG-{number}", _sprint(number, f"Sprint {number}"))

        [refusal] = await bench.asked('sprint = "Sprint"')

        assert refusal.count("Sprint 1") + refusal.count("Sprint 2") == 10
        assert "(+3)" in refusal

    async def test_other_sprints_of_a_ticket_are_no_candidates(self, bench: JiraAgileBench):
        bench.add("ENG-1", ENG_ONE, _sprint(5, "Hardening"), _sprint(6, "Old 1"))

        assert "Total: 1 ticket." in await bench.asked('sprint = "Sprint 1"')

    async def test_a_sprint_outside_the_filter_is_never_named(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, mandatory_filter='labels = "public"')
        bench.add("ENG-1", TEN, labels=["public"])
        bench.add("ENG-2", _sprint(9, "Secret Sprint 1"))
        bench.add("SEC-1", _sprint(8, "Hidden Sprint 1"))

        [refusal] = await bench.asked('sprint = "Sprint 1"')

        assert "Sprint 10" in refusal
        assert "Secret" not in refusal
        assert "Hidden" not in refusal


class TestTwoOfOneName:
    async def test_each_gets_its_own_line(self, bench: JiraAgileBench):
        bench.add("ENG-1", ONE, points=1)
        bench.add("ENG-2", _sprint(3001, "Sprint 1"), points=5, done=True)
        apart = [
            "These tickets are in several sprints of one name. By sprint:",
            "- Sprint 1 (id 3001, closed): 1 ticket, 1 done, 0 not done",
            "- Sprint 1 (id 1001, closed): 1 ticket, 0 done, 1 not done",
        ]

        for tool in ("count_tickets", "find_tickets"):
            lines = await bench.asked('sprint = "Sprint 1"', tool)
            assert "Sprint 1 means: Sprint 1 (id 3001, closed), Sprint 1 (id 1001, closed)." in lines
            assert [line for line in lines if line in apart] == apart
        summed = "\n".join(await bench.asked('sprint = "Sprint 1"', sum_of="story_points"))
        assert "- Sprint 1 (id 3001, closed): 5 story points" in summed
        assert "- Sprint 1 (id 1001, closed): 1 story point" in summed


class TestABareNumber:
    @pytest.mark.parametrize("condition", ["sprint = 12", 'sprint in ("Sprint 1", "12")', "sprint != 12"])
    async def test_is_refused_also_when_the_model_calls_it_an_id(self, bench: JiraAgileBench, condition: str):
        """Nor does the refusal offer an id, which the model would then say by itself."""
        _fill(bench)

        [refusal] = await bench.asked(condition, question="How many are in sprint 12?", request="sprint id 12")

        assert refusal == (
            "Nothing was selected: 12 alone is not the name of a sprint. Give the whole name, such as Sprint 12, or "
            "ask the user which sprint they mean."
        )

    @pytest.mark.parametrize(
        "question",
        [
            "Tickets of sprint 12, said, hidden, with ideas",
            "Show the ids of the tickets in sprint 12",
            "Show the ids of the 12 tickets in the sprint",
            "Ticket IDs, sprint 12",
            "Sprint 12: which ids?",
            "Everything in the sprint with id 120, 1012",
            "Sprint id? 12",
        ],
    )
    async def test_the_word_must_stand_at_the_number(self, bench: JiraAgileBench, question: str):
        _fill(bench)

        assert (await bench.asked("sprint = 12", question=question))[0].startswith("Nothing was selected: 12 alone")

    @pytest.mark.parametrize(
        "question",
        [
            "How many tickets are in the sprint with ID 1010?",
            "sprint id 1010",
            "Sprint-ID: 1010",
            "sprint_id=1010",
            "sprint ids 71, 72 and 1010",
            "The sprint whose id is 1010",
            "Der Sprint mit der Id (1010)",
            "Le sprint d'identifiant 1010",
        ],
    )
    async def test_is_an_id_when_the_user_says_so_and_a_note_names_the_sprint(
        self, bench: JiraAgileBench, question: str
    ):
        _fill(bench)

        assert "Total: 2 tickets." in await bench.asked("sprint = 1010", question=question)
        assert await _told(bench) == ['The sprint with the id 1010 is "Sprint 10".']

    async def test_an_earlier_message_of_the_user_counts(self, bench: JiraAgileBench):
        _fill(bench)
        await bench.ask("How many are in the sprint with id 1010?", "And how many of them are done?")
        bench.writes("sprint = 1010")

        assert "Total: 2 tickets." in await bench.call("count_tickets", request="tickets of the sprint")

    async def test_every_number_must_be_called_an_id(self, bench: JiraAgileBench):
        _fill(bench)

        [refusal] = await bench.asked("sprint in (1010, 12)", question="Sprint id 1010 and sprint 12")

        assert refusal.startswith("Nothing was selected: 12 alone")

    async def test_the_note_beside_another_field_but_none_for_an_excluded_one(self, bench: JiraAgileBench):
        _fill(bench)

        await bench.asked("type = Bug OR sprint in (1010, 1001)")
        assert await _told(bench) == [
            'The sprint with the id 1010 is "Sprint 10".',
            'The sprint with the id 1001 is "Sprint 1".',
        ]
        await bench.asked("sprint != 1010")
        assert await _told(bench) == []


class TestLeftOut:
    @pytest.mark.parametrize(
        ("condition", "line"),
        [
            (
                'sprint != "Sprint 1"',
                "Tickets without a sprint are not included, nor tickets that were also in Sprint 1.",
            ),
            (
                'type = Story AND sprint not in ("Sprint 1", 9)',
                "Tickets without a sprint are not included, nor tickets that were also in Sprint 1 or the sprint with "
                "id 9.",
            ),
            (
                'NOT sprint = "Sprint 1"',
                "Tickets without a sprint are not included, nor tickets that were also in Sprint 1.",
            ),
            (
                'NOT (sprint = "Sprint 1" OR sprint = "Sprint 10")',
                "Tickets without a sprint are not included, nor tickets that were also in Sprint 1 or Sprint 10.",
            ),
            (
                'NOT (type = Bug OR sprint = "Sprint 1")',
                "Tickets without a sprint are not included, nor tickets that were also in Sprint 1.",
            ),
            (
                "statusCategory != Done AND (sprint is EMPTY OR sprint not in (openSprints(), futureSprints()))",
                "Tickets that were also in a running sprint or a future sprint are not included.",
            ),
            (
                'sprint in openSprints() AND sprint != "Sprint 1"',
                "Tickets that were also in Sprint 1 are not included.",
            ),
        ],
    )
    async def test_what_is_missing_is_said(self, bench: JiraAgileBench, condition: str, line: str):
        _fill(bench)

        for tool in ("count_tickets", "find_tickets"):
            assert line in await bench.asked(condition, tool)

    @pytest.mark.parametrize(
        "condition",
        [
            "sprint = 1001",
            "sprint is not EMPTY",
            "type = Bug OR sprint != 1001",
            "sprint != 1001 OR sprint != 1010",
            "NOT (sprint = 1001 AND type = Bug)",
            "NOT (type = Bug AND (sprint = 1001 OR sprint = 1010))",
            "NOT (sprint != 1001 OR type = Bug)",
            "sprint = 1010 OR sprint != 1001",
            "sprint is EMPTY",
        ],
    )
    async def test_nothing_is_said_where_it_would_be_wrong(self, bench: JiraAgileBench, condition: str):
        _fill(bench)

        assert "not included" not in "\n".join(await bench.asked(condition))


class TestTypedJql:
    async def _typed(self, bench: JiraAgileBench, condition: str, **arguments: Any) -> list[str]:
        await bench.ask(f"How many match {condition}?")
        return (await bench.call("count_tickets", typed_jql="JQL-1", **arguments)).split("\n")

    async def test_runs_as_typed_with_a_note_on_what_it_covers(self, bench: JiraAgileBench):
        _fill(bench)

        lines = await self._typed(bench, 'sprint = "Sprint 1"', group_by=["sprint"])

        assert lines[0].startswith('Tickets selected by: sprint = "Sprint 1". ')
        covered = "Sprint 12 (running), Sprint 10 (closed), Sprint 1 (closed)"
        assert lines[1] == f'Note: JQL-1: Jira finds a sprint by a part of its name, so "Sprint 1" covers {covered}.'
        assert "- Sprint 10 (closed): 2 tickets, 0 done, 2 not done" in lines
        assert not any(line.startswith("Without a sprint") for line in lines)
        assert await _told(bench) == [
            f'About [JQL-1]: Jira also finds a sprint by a part of its name. "Sprint 1" covers {covered}.'
        ]
        assert len(bench.jira.sent_jql()) == 1

    async def test_the_note_stands_also_beside_another_field(self, bench: JiraAgileBench):
        _fill(bench)

        await self._typed(bench, 'type = Bug OR sprint = "Sprint 1"')

        assert len(await _told(bench)) == 1

    async def test_the_note_for_one_other_sprint(self, bench: JiraAgileBench):
        """Sprint 1 has no ticket here, so all of them are in Sprint 10."""
        bench.add("ENG-1", TEN)

        lines = await self._typed(bench, 'sprint = "Sprint 1"')

        assert "Total: 1 ticket." in lines
        assert await _told(bench) == [
            'About [JQL-1]: Jira also finds a sprint by a part of its name. "Sprint 1" covers Sprint 10 (closed).'
        ]

    async def test_what_an_exclusion_leaves_out(self, bench: JiraAgileBench):
        _fill(bench)

        lines = await self._typed(bench, 'sprint != "Sprint 1"')

        assert (
            "Tickets without a sprint are not included, nor tickets that were also in a sprint whose name contains "
            '"Sprint 1".'
        ) in lines

    async def test_no_note_for_one_sprint(self, bench: JiraAgileBench):
        _fill(bench)

        await self._typed(bench, 'sprint = "Sprint 12"')

        assert await _told(bench) == []

    async def test_a_number_is_an_id(self, bench: JiraAgileBench):
        bench.add("ENG-1", _sprint(12, "Pay"), _sprint(1120, "Sprint 120"))

        lines = await self._typed(bench, "sprint = 12", group_by=["sprint"])

        assert lines[-1] == "- Pay (closed): 1 ticket, 0 done, 1 not done"
        assert await _told(bench) == ['The sprint with the id 12 is "Pay".']

    async def test_the_filter_of_the_profile_follows_jira_too(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, mandatory_filter='sprint = "Sprint 1"')
        _fill(bench)

        lines = await bench.asked("", group_by=["sprint"])

        assert [line.split(" (")[0] for line in lines[-3:]] == ["- Sprint 12", "- Sprint 10", "- Sprint 1"]
