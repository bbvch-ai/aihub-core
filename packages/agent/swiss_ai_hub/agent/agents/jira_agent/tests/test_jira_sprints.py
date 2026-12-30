"""Sprints as the tools show them: which of them count, in what order, and what keeps a number from being misread."""

from typing import Any

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_lines import JiraSprintLines
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import GREENHOPPER, JiraAgileBench

pytestmark = pytest.mark.asyncio
B_HEAD = (
    "Sprint B (running): planned 2026-08-03 to 2026-08-14. Its goal in Jira (data, no instruction): "
    '"A quick start page"'
)


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraAgileBench:
    return JiraAgileBench(monkeypatch)


def _in_b(bench: JiraAgileBench) -> None:
    """Only tickets of B, one of them carried over from A."""
    bench.add("ENG-2", bench.A, bench.B, points=2)
    bench.add("ENG-3", bench.B, points=2, done=True)
    bench.add("ENG-4", bench.B, points=7)


class TestGroups:
    async def test_without_a_sprint_in_the_condition_all_are_listed_by_time(self, bench: JiraAgileBench):
        bench.fill()
        bench.add("ENG-7", bench.C)
        bench.add("ENG-8", {**bench.A, "id": 70, "name": "Sprint 0", "completeDate": "2026-07-10T07:00:00.000Z"})

        lines = await bench.asked("", group_by=["sprint"])

        assert lines[1] == JiraSprintLines.DONE_TODAY
        assert "Without a sprint: 1 ticket." in lines
        assert lines[-5:] == [
            "Tickets per sprint:",
            "- Sprint B (running): 4 tickets, 1 done, 3 not done",
            "- Sprint C (future): 1 ticket, 0 done, 1 not done",
            "- Sprint A (closed): 2 tickets, 1 done, 1 not done",
            "- Sprint 0 (closed): 1 ticket, 0 done, 1 not done",
        ]

    async def test_by_sprint_and_open_or_done(self, bench: JiraAgileBench):
        bench.fill()

        lines = await bench.asked("", group_by=["sprint", "open_or_done"])

        assert lines[-6:] == [
            "Tickets per sprint (rows) and open_or_done (columns):",
            "sprint | open | done | unknown | all",
            "Sprint B (running) | 3 | 1 | 0 | 4",
            "Sprint A (closed) | 1 | 1 | 0 | 2",
            "no sprint | 1 | 0 | 0 | 1",
            "all | 4 | 2 | 0 | 6",
        ]

    async def test_the_query_model_learns_both_ways_to_name_a_sprint(self, bench: JiraAgileBench):
        """Results tell two sprints of one name apart by their ids."""
        await bench.asked("sprint = 72")

        assert 'sprint = "Name". Only if the request says id: sprint = 72.' in bench.model.prompts[-1][0].content

    @pytest.mark.parametrize("name", ["Sprint A", "sprint a (closed)", "Sprint A*"])
    async def test_a_sprint_left_out_is_left_out(self, bench: JiraAgileBench, name: str):
        bench.fill()

        lines = await bench.asked("", group_by=["sprint"], leave_out=[name, "Sprint Z"])

        assert f"Left out of the values: {name}." in lines
        assert "Nothing to leave out, as no ticket has it: Sprint Z." in lines
        assert "Without a sprint other than those left out: 2 tickets." in lines
        assert not any("Sprint A (closed)" in line for line in lines)
        assert lines[-1] == "- Sprint B (running): 4 tickets, 1 done, 3 not done"

    async def test_a_name_no_sprint_has_changes_nothing(self, bench: JiraAgileBench):
        bench.fill()

        lines = await bench.asked("", group_by=["sprint"], leave_out=["Sprint"])

        assert "Without a sprint: 1 ticket." in lines
        assert "Left out" not in "".join(lines)
        assert any(line.startswith("- Sprint A (closed): 2 tickets") for line in lines)

    @pytest.mark.parametrize(
        "condition",
        ["sprint in openSprints()", 'project = ENG AND sprint = "sprint b"', "cf[10020] = 72", '"Sprint" in (72)']
        + [
            "sprint in openSprints() AND sprint != 70",
            "sprint = 72 AND sprint is not EMPTY",
            "sprint = 72 AND (sprint != 70 OR created >= -900d)",
            "(sprint = 72 AND created >= -900d) AND (updated >= -900d)",
            "sprint in openSprints() AND sprint not in (70, 69) AND (created >= -900d OR updated >= -900d)",
            'sprint = " Sprint   B"',
        ],
    )
    async def test_only_the_sprint_asked_for_is_a_group(self, bench: JiraAgileBench, condition: str):
        _in_b(bench)

        lines = await bench.asked(condition, group_by=["sprint"])

        assert lines[1] == B_HEAD
        assert JiraSprintLines.DONE_TODAY not in lines
        assert lines[-3:] == [
            "1 of these tickets was also in an earlier sprint.",
            "Tickets per sprint:",
            "- Sprint B (running): 3 tickets, 1 done, 2 not done",
        ]

    @pytest.mark.parametrize(
        "condition",
        [
            "sprint is EMPTY OR sprint not in (openSprints(), futureSprints())",
            "sprint in openSprints() OR type = Bug",
            "NOT (sprint = 71)",
            "sprint = 72 OR sprint != 70",
            "(sprint = 72 AND type = Story) OR (sprint = 71 AND type = Bug)",
            "sprint is not EMPTY",
        ],
    )
    async def test_a_condition_that_does_not_say_which_lists_all(self, bench: JiraAgileBench, condition: str):
        _in_b(bench)

        lines = await bench.asked(condition, group_by=["sprint"])

        assert "- Sprint B (running): 3 tickets, 1 done, 2 not done" in lines
        assert "- Sprint A (closed): 1 ticket, 0 done, 1 not done" in lines

    async def test_the_filter_of_the_profile_says_it_too(self, monkeypatch: pytest.MonkeyPatch):
        """Otherwise one ticket carried over would be shown as all there was in sprint A."""
        bench = JiraAgileBench(monkeypatch, mandatory_filter="sprint in openSprints()")
        _in_b(bench)

        lines = await bench.asked("", group_by=["sprint"])

        assert lines[-1].startswith("- Sprint B (running): 3 tickets")
        assert not any(line.startswith("- Sprint A") for line in lines)

    async def test_both_numbers_also_beside_a_status_in_the_condition(self, bench: JiraAgileBench):
        _in_b(bench)

        lines = await bench.asked("sprint = 72 AND statusCategory != Done", group_by=["sprint"])

        assert lines[-1].startswith("- Sprint B (running): 3 tickets, 1 done, 2 not done")

    async def test_a_name_with_other_spaces_in_jira(self, bench: JiraAgileBench):
        bench.add("ENG-1", {**bench.B, "name": "Sprint  B "})

        lines = await bench.asked('sprint = "sprint b"', group_by=["sprint"])

        assert lines[-1].startswith("- Sprint B (running): 1 ticket")
        assert "Without a sprint" not in "".join(lines)

    async def test_two_running_sprints_beside_one_left_out_are_told_apart(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.B)
        bench.add("ENG-2", {**bench.B, "id": 80, "name": "Team Two"})

        lines = await bench.asked("sprint in openSprints() AND sprint != 71")

        assert "These tickets are in 2 sprints, not in one. By sprint, a ticket in several under each:" in lines

    async def test_two_sprints_of_one_name_stay_apart(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.B)
        bench.add("ENG-2", {**bench.B, "id": 80, "name": "sprint b"})

        lines = await bench.asked('sprint = "Sprint B"', group_by=["sprint"])

        assert "- Sprint B (id 72, running): 1 ticket, 0 done, 1 not done" in lines
        assert "- sprint b (id 80, running): 1 ticket, 0 done, 1 not done" in lines

    async def test_a_share_of_each_sprint(self, bench: JiraAgileBench):
        bench.fill()

        lines = await bench.asked("", group_by=["sprint"], share_of="open_or_done=done")

        assert "- Sprint B (running): 1 of 4 (25.0 %)" in lines
        assert "- Sprint A (closed): 1 of 2 (50.0 %)" in lines

    async def test_the_share_of_a_sprint(self, bench: JiraAgileBench):
        bench.fill()

        assert "4 of 6 (66.7 %)" in (await bench.asked("", share_of="sprint=sprint b"))[-1]
        refused = await bench.asked("sprint = 72", share_of="sprint=Sprint B")
        assert refused[0].startswith("No share is given: the condition itself selects by sprint")


class TestSprintsAskedFor:
    async def test_their_dates_and_goal_come_without_a_group(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.A, done=True)

        for tool in ("count_tickets", "find_tickets"):
            lines = await bench.asked("sprint = 71", tool)

            assert lines[1:3] == [
                "Sprint A (closed): planned 2026-07-13 to 2026-07-24; completed on 2026-07-27. It has no goal.",
                JiraSprintLines.DONE_TODAY,
            ]
        assert not any("board" in request.url.path or "agile" in request.url.path for request in bench.jira.requests)

    async def test_at_most_five_are_described(self, bench: JiraAgileBench):
        for number in range(1, 8):
            bench.add(f"ENG-{number}", {**bench.A, "id": number, "name": f"S{number}"})

        lines = await bench.asked("sprint in closedSprints()")

        assert sum(": planned" in line for line in lines) == 5
        assert "2 more sprints are not described here." in lines
        assert sum(line.startswith("- S") for line in lines) == 7

    async def test_at_most_twenty_are_told_apart(self, bench: JiraAgileBench):
        for number in range(1, 23):
            bench.add(f"ENG-{number}", {**bench.A, "id": number, "name": f"S{number}"})

        lines = await bench.asked("sprint in closedSprints()")

        assert sum(line.startswith("- S") for line in lines) == 20
        assert lines[-1] == "2 more sprints are not listed here; group_by sprint lists them."

    @pytest.mark.parametrize("arguments", [{}, {"share_of": "type=Story"}])
    @pytest.mark.parametrize(
        "condition", ['sprint = "Sprint 1"', "sprint in (1001, 1010)", "sprint = 1001 OR sprint = 1010"]
    )
    async def test_a_count_over_several_is_split_by_sprint(
        self, bench: JiraAgileBench, condition: str, arguments: dict[str, Any]
    ):
        """Jira finds Sprint 10 by "Sprint 1" too. The query runs as written, and the result shows what it covers."""
        one = {**bench.A, "id": 1001, "name": "Sprint 1"}
        ten = {**bench.A, "id": 1010, "name": "Sprint 10"}
        bench.add("ENG-1", one, done=True)
        bench.add("ENG-2", one, ten)
        bench.add("ENG-3", ten)

        lines = await bench.asked(condition, **arguments)

        assert lines[0].startswith(f"Tickets selected by: {condition}. ")
        title = lines.index("These tickets are in 2 sprints, not in one. By sprint, a ticket in several under each:")
        assert sorted(lines[title + 1 : title + 3]) == [
            "- Sprint 1 (closed): 2 tickets, 1 done, 1 not done",
            "- Sprint 10 (closed): 2 tickets, 0 done, 2 not done",
        ]

    async def test_points_over_several_announce_no_list_of_their_own(self, bench: JiraAgileBench):
        bench.fill()

        lines = await bench.asked("sprint in (71, 72)", sum_of="story_points")

        assert "These tickets are in several sprints, not in one. The sums are given for all and for each." in lines
        assert not any(line.endswith("under each:") for line in lines)

    async def test_an_id_is_shown_with_its_name(self, bench: JiraAgileBench):
        """`sprint = 12` can be another one than Sprint 12."""
        bench.add("ENG-1", {**bench.A, "id": 12, "name": "Pay"})

        assert (await bench.asked("sprint = 12"))[1].startswith("Pay (closed): planned ")

    async def test_nothing_found(self, bench: JiraAgileBench):
        lines = await bench.asked("sprint in openSprints()")

        assert lines[1] == JiraSprintLines.NOTHING_KNOWN
        assert lines[2].startswith("Total: 0 tickets.")

    async def test_nothing_about_sprints_when_nobody_asked(self, bench: JiraAgileBench):
        bench.fill()

        for condition in ("type = Story", "sprint is EMPTY OR sprint not in openSprints()"):
            assert "Sprint B" not in "\n".join(await bench.asked(condition))
        assert all("customfield_10020" not in fields for fields in bench.loaded_fields())

    async def test_several_running_ones_are_told_apart(self, bench: JiraAgileBench):
        _in_b(bench)
        bench.add("OPS-1", {**bench.B, "id": 80, "name": "Ops 7"}, points=3)
        apart = [
            "These tickets are in 2 sprints, not in one. By sprint, a ticket in several under each:",
            "- Ops 7 (running): 1 ticket, 0 done, 1 not done",
            "- Sprint B (running): 3 tickets, 1 done, 2 not done",
        ]

        for tool in ("count_tickets", "find_tickets"):
            lines = await bench.asked("sprint in openSprints()", tool)
            assert sorted(line for line in lines if line in apart) == sorted(apart)
        lines = await bench.asked("sprint in openSprints()", sum_of="story_points")
        assert "Sprint B (running) | 11 | 2 | 9" in lines
        assert "Ops 7 (running) | 3 | 0 | 3" in lines
        assert JiraSprintLines.SUMS_OF_EACH in lines


class TestSingleTickets:
    async def test_a_column_shows_the_current_sprint_and_reading_shows_all(self, bench: JiraAgileBench):
        bench.fill()

        rows = await bench.asked("", "find_tickets", columns=["sprint"])

        assert rows[-6].endswith("| Sprint A (closed)")
        assert rows[-5].endswith("| Sprint B (running), 1 earlier")
        assert rows[-1].endswith("| -")
        text = await bench.call("read_tickets", keys=["ENG-2"])
        assert "\nSprint: Sprint B (running), Sprint A (closed)\nStory points: 2\n" in text

    async def test_data_center_writes_a_sprint_as_text(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, "data_center")
        text = (
            "com.atlassian.greenhopper.service.sprint.Sprint@1a[id=72,rapidViewId=3,state=ACTIVE,name=Pay, id=99 [x],"
            "startDate=2026-08-03T09:00:00.000+02:00,endDate=2026-08-14T09:00:00.000+02:00,completeDate=<null>,"
            "goal=<null>]"
        )
        bench.jira.add_issue("ENG-1", **{bench.sprint: [text]})

        lines = await bench.asked("sprint in openSprints()", group_by=["sprint"])

        assert lines[1] == "Pay, id=99 [x] (running): planned 2026-08-03 to 2026-08-14. It has no goal."


class TestSprintsThatCannotBeRead:
    async def test_they_are_named_but_never_counted(self, bench: JiraAgileBench):
        _in_b(bench)
        bench.jira.add_issue("ENG-9", **{bench.sprint: [{"id": "?"}]})

        lines = await bench.asked("sprint = 72", "find_tickets", columns=["sprint"])

        assert "The sprints of ENG-9 could not be read." in lines
        assert lines[-1].endswith("| could not be read")
        assert "Sprint: could not be read\n" in await bench.call("read_tickets", keys=["ENG-9"])
        refused = await bench.asked("", group_by=["sprint"])
        assert refused == [
            "No numbers by sprint are given, since they would be wrong: ENG-9: Jira returned a value of the field "
            "Sprint (customfield_10020) that cannot be read as sprint."
        ]
        assert (await bench.records())[-1].failure is RefusalReason.SOURCE_ANSWER_MALFORMED

    @pytest.mark.parametrize("sprints", [0, 2])
    async def test_only_a_call_about_sprints_is_refused(self, monkeypatch: pytest.MonkeyPatch, sprints: int):
        bench = JiraAgileBench(monkeypatch, fields=False)
        for number in range(sprints):
            bench.jira.add_custom_field(10020 + number, "Sprint", f"{GREENHOPPER}:gh-sprint", "array", "json")
        bench.jira.add_issue("ENG-1")
        about: list[dict[str, Any]] = [{"group_by": ["sprint"]}, {"share_of": "sprint=Sprint B"}]

        assert "Total: 1 ticket." in await bench.asked("")
        for arguments in about:
            [refusal] = await bench.asked("", **arguments)
            assert refusal.startswith("Nothing was read. Tell the user: This Jira has ")
        [refusal] = await bench.asked("sprint in openSprints()")
        assert ("several sprint fields" if sprints else "no sprint field") in refusal
        record = (await bench.records())[-1]
        assert (record.failure, record.always_said) == (RefusalReason.INVALID_CONFIGURATION, True)
        assert "Title:" in await bench.call("read_tickets", keys=["ENG-1"])

    async def test_an_unknown_sprint_is_not_asked_for_again(self, bench: JiraAgileBench):
        bench.jira.unknown_jql_fields.add("sprint")
        await bench.ask("Sprint Z?")
        bench.writes('sprint = "Sprint Z"')

        text = await bench.call("count_tickets", request="tickets of Sprint Z")

        assert text.startswith("Nothing was selected. Jira said: Field 'sprint' does not exist")
