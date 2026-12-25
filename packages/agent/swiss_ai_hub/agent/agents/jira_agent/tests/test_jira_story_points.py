"""Story points and other numbers added up by code: one sum per project and field, never one over both."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_lines import JiraSprintLines
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import GREENHOPPER, OF_USERS, JiraAgileBench

pytestmark = pytest.mark.asyncio
APART = "Each sum stands for itself; never add them up."


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraAgileBench:
    return JiraAgileBench(monkeypatch)


class TestSums:
    async def test_done_and_not_done_and_what_has_no_points(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.B, points=2, done=True)
        bench.add("ENG-2", bench.B, points=2)
        bench.add("ENG-3", bench.B, points=7)
        bench.add("ENG-4", bench.B)

        lines = await bench.asked("sprint in openSprints()", sum_of="story_points")

        assert lines[-1] == (
            "ENG, Story Points: 11 story points (2 done, 18.2 %; 9 not done, 81.8 %) on 3 tickets; 1 ticket has none. "
            "Average over the 3 tickets with a value: 3.67."
        )
        assert [record.counted_in_groups for record in await bench.records()] == [True]

    async def test_two_fields_are_two_sums_and_a_project_without_any_says_so(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, project_keys=["ENG", "OPS", "SEC"])
        bench.add("ENG-1", points=27)
        bench.add("OPS-1", **{bench.estimate: 3})
        bench.add("SEC-1")
        bench.add("SEC-2")

        lines = await bench.asked("", sum_of="story_points")

        assert lines[-4:] == [
            APART,
            "ENG, Story Points: 27 story points (0 done, 0.0 %; 27 not done, 100.0 %) on 1 ticket. Average over the 1 "
            "ticket with a value: 27.",
            "OPS, Story point estimate: 3 story points (0 done, 0.0 %; 3 not done, 100.0 %) on 1 ticket. Average over "
            "the 1 ticket with a value: 3.",
            "SEC: no story points found; 2 tickets.",
        ]
        assert "30" not in "".join(lines)

    async def test_a_stray_value_in_the_other_field_is_a_sum_of_its_own(self, bench: JiraAgileBench):
        bench.add("ENG-1", points=5)
        bench.add("ENG-2", **{bench.estimate: 1})
        bench.add("ENG-3")

        lines = await bench.asked("", sum_of="story_points")

        assert lines[-3] == APART
        assert lines[-2].startswith("ENG, Story Points: 5 story points")
        assert lines[-1].startswith("ENG, Story point estimate: 1 story point (")
        assert all("on 1 ticket; 1 ticket has none." in line for line in lines[-2:])

    async def test_no_done_and_not_done_when_a_status_is_selected(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.B, points=2)
        bench.add("ENG-2", bench.B, points=7)
        condition = "sprint = 72 AND statusCategory != Done"

        assert (await bench.asked(condition, sum_of="story_points"))[-2:] == [
            "The condition selects by status, so the points are not split into done and not done.",
            "ENG, Story Points: 9 story points on 2 tickets. Average over the 2 tickets with a value: 4.5.",
        ]
        lines = await bench.asked(condition, sum_of="story_points", group_by=["sprint"])
        assert (
            "The condition selects by status, so the points are not split into done and not done and this is not all "
            "of each sprint."
        ) in lines
        assert lines[-2:] == ["sprint | story points", "Sprint B (running) | 9"]

    async def test_decimals_are_exact(self, bench: JiraAgileBench):
        for number, points in enumerate((0.1, 0.2, 100.0), start=1):
            bench.add(f"ENG-{number}", points=points)

        assert "ENG, Story Points: 100.3 story points" in (await bench.asked("", sum_of="story_points"))[-1]


class TestPerValue:
    async def test_per_sprint_with_the_sentence_on_velocity(self, bench: JiraAgileBench):
        bench.fill()

        lines = await bench.asked("", sum_of="story_points", group_by=["sprint"])

        assert f"{JiraSprintLines.NO_VELOCITY} {JiraSprintLines.NO_COMMITMENT}" in lines
        assert lines[-6:] == [
            "ENG, Story Points, highest: Sprint B (running) (11). Lowest: Sprint A (closed) (5).",
            "ENG, Story Points per sprint:",
            "sprint | story points | story points done | story points not done | tickets without story points",
            "Sprint B (running) | 11 | 2 | 9 | 1",
            "Sprint A (closed) | 5 | 3 | 2 | 0",
            "no sprint | 5 | 0 | 5 | 0",
        ]
        assert "A ticket with several of the values counts under each." in lines

    async def test_no_number_of_done_tickets_stands_beside_the_points(self, bench: JiraAgileBench):
        """A model gave the 1 ticket done as the points done."""
        bench.fill()

        for arguments in ({}, {"terms": ["summary"]}, {"group_by": ["sprint"]}):
            lines = await bench.asked("sprint in openSprints()", sum_of="story_points", **arguments)

            assert not any(line.startswith("Done:") or " tickets, " in line for line in lines)

    async def test_a_value_without_any_points_is_no_lowest(self, bench: JiraAgileBench):
        bench.add("ENG-1", points=5, issuetype={"name": "Story"})
        bench.add("ENG-2", points=3, issuetype={"name": "Bug"})
        bench.add("ENG-3", issuetype={"name": "Task"})

        lines = await bench.asked("", sum_of="story_points", group_by=["type"])

        assert "ENG, Story Points, highest: Story (5). Lowest: Bug (3)." in lines
        assert lines[-4:] == [
            "type | story points | story points done | story points not done | less than the highest | tickets without "
            "story points",
            "Story | 5 | 0 | 5 | 0 | 0",
            "Bug | 3 | 0 | 3 | 2 | 0",
            "Task | - | - | - | - | 1",
        ]

    async def test_no_more_rows_than_a_list_of_groups_has(self, bench: JiraAgileBench):
        for number in range(1, 104):
            bench.add(f"ENG-{number}", points=number, labels=[f"label-{number}"])

        lines = await bench.asked("", sum_of="story_points", group_by=["label"])

        assert sum(line.startswith("label-") for line in lines) == 100
        assert lines[-1] == "3 more values are not shown."

    async def test_per_project_the_sums_say_it_already(self, bench: JiraAgileBench):
        bench.add("ENG-1", points=5)
        bench.add("OPS-1", points=3)

        lines = await bench.asked("", sum_of="story_points", group_by=["project"])

        assert [line.split(":")[0] for line in lines[-3:]] == [
            "Each sum stands for itself; never add them up.",
            "ENG, Story Points",
            "OPS, Story Points",
        ]

    async def test_points_in_the_other_field_are_not_missing(self, bench: JiraAgileBench):
        """A row for them would call a ticket with an estimate one without."""
        bench.add("ENG-1", bench.B, points=5)
        bench.add("ENG-2", **{bench.estimate: 1})
        bench.add("ENG-3", bench.A)

        lines = await bench.asked("", sum_of="story_points", group_by=["sprint"])

        titles = "sprint | story points | story points done | story points not done | tickets without story points"
        tables = [index for index, line in enumerate(lines) if line == titles]
        assert [lines[index + 1 : index + 3] for index in tables] == [
            ["Sprint B (running) | 5 | 0 | 5 | 0", "Sprint A (closed) | - | - | - | 1"],
            ["Sprint A (closed) | - | - | - | 1", "no sprint | 1 | 0 | 1 | 0"],
        ]

    @pytest.mark.parametrize(
        ("mandatory_filter", "by"), [("status = Done", "status"), ("resolution = Fixed", "resolution")]
    )
    async def test_a_profile_that_sees_one_side(self, monkeypatch: pytest.MonkeyPatch, mandatory_filter: str, by: str):
        bench = JiraAgileBench(monkeypatch, mandatory_filter=mandatory_filter)
        bench.add("ENG-1", bench.A, points=5, done=True)

        lines = await bench.asked("", sum_of="story_points", group_by=["sprint"])

        assert (
            f"The fixed filter of this profile selects by {by}, so the points are not split into done and not done and "
            "this is not all of each sprint."
        ) in lines
        assert lines[-2:] == ["sprint | story points", "Sprint A (closed) | 5"]

    async def test_a_sum_says_that_it_includes_what_is_left_out(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.A, points=14)
        bench.add("ENG-2", bench.B, points=5)

        lines = await bench.asked("", sum_of="story_points", group_by=["sprint"], leave_out=["Sprint A", "Sprint Z"])

        about = lines.index(
            "Left out of the values: Sprint A. Only the rows are missing: every total still includes their tickets."
        )
        assert lines[about + 1] == "Nothing to leave out, as no ticket has it: Sprint Z."
        assert any(line.startswith("ENG, Story Points: 19 story points") for line in lines[about:])
        assert "Sprint A (closed)" not in "\n".join(lines)

    async def test_a_project_left_out_has_no_sum(self, bench: JiraAgileBench):
        bench.add("ENG-1", points=5)
        bench.add("OPS-1", points=3)

        lines = await bench.asked("", sum_of="story_points", group_by=["project"], leave_out=["eng"])

        assert lines[-2] == "Left out of the values: eng."
        assert lines[-1].startswith("OPS, Story Points: 3 story points")


class TestShares:
    async def test_the_share_is_of_the_points(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.A, points=6, issuetype={"name": "Bug"})
        bench.add("ENG-2", bench.A, points=2)
        bench.add("ENG-3", bench.B, points=2)

        lines = await bench.asked("", sum_of="story_points", share_of="type=bug", group_by=["sprint"])

        assert "These are shares of the story points, not of the tickets." in lines
        assert lines[-4:] == [
            "ENG, Story Points, share of type=bug: 6 of 10 (60.0 %).",
            "ENG, Story Points, share of type=bug within each sprint:",
            "- Sprint B (running): 0 of 2 (0.0 %)",
            "- Sprint A (closed): 6 of 8 (75.0 %)",
        ]

    async def test_bugs_nobody_estimated_are_no_bugs_without_effort(self, bench: JiraAgileBench):
        bench.add("ENG-1", bench.A, points=8)
        for number in (2, 3, 4):
            bench.add(f"ENG-{number}", bench.B, issuetype={"name": "Bug"})
        bench.add("ENG-5", points=2)

        lines = await bench.asked("", sum_of="story_points", share_of="type=Bug", group_by=["sprint"])

        assert lines[-6:] == [
            "ENG, without story points: 3 of 5 tickets; 3 of 3 with type=Bug.",
            "ENG, Story Points, share of type=Bug: 0 of 10 (0.0 %).",
            "ENG, Story Points, share of type=Bug, without a sprint: 0 of 2 (0.0 %).",
            "ENG, Story Points, share of type=Bug within each sprint:",
            "- Sprint A (closed): 0 of 8 (0.0 %)",
            "- Sprint B (running): none on 3 tickets",
        ]

    async def test_no_more_shares_than_a_list_of_groups_has(self, bench: JiraAgileBench):
        for number in range(1, 104):
            bench.add(f"ENG-{number}", points=number, labels=[f"label-{number}"])

        lines = await bench.asked("", sum_of="story_points", share_of="type=Story", group_by=["label"])

        assert sum(line.startswith("- label-") for line in lines) == 100
        assert lines[-1] == "3 more values are not shown."

    async def test_a_part_without_a_ticket_has_no_points(self, bench: JiraAgileBench):
        bench.add("ENG-1", points=5)

        lines = await bench.asked("", sum_of="story_points", share_of="open_or_done=done")

        assert lines[-1] == "ENG, Story Points, share of open_or_done=done: 0 of 5 (0.0 %)."

        bench.add("ENG-2")
        lines = await bench.asked("", sum_of="story_points", share_of="open_or_done=done")
        assert lines[-2] == "ENG, without story points: 1 of 2 tickets."

    async def test_no_share_of_the_only_resolution_there_is(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, mandatory_filter="statusCategory = Done")
        bench.add("ENG-1", points=5, done=True, resolution={"name": "Fixed"})

        lines = await bench.asked("", sum_of="story_points", share_of="resolution=Fixed")

        assert lines[-1].startswith("No share is given: this profile sees only finished tickets, and all found have")

    async def test_no_share_of_nothing(self, bench: JiraAgileBench):
        bench.add("ENG-1", points=0)

        lines = await bench.asked("", sum_of="story_points", share_of="open_or_done=done")

        assert lines[-1] == "ENG, Story Points, share of open_or_done=done: no share, as the sum is 0."


class TestTheRightField:
    async def test_the_field_the_administrator_names_is_the_only_one(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, additional_fields=["Story Points"])
        bench.add("ENG-1", points=5)
        bench.add("OPS-1", **{bench.estimate: 3})

        lines = await bench.asked("", sum_of="story_points")

        assert lines[-2].startswith("ENG, Story Points: 5 story points")
        assert lines[-1] == "OPS: no story points found; 1 ticket."
        assert not any(bench.estimate in fields for fields in bench.loaded_fields())

    async def test_a_field_of_another_name_is_added_up_by_its_name(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraAgileBench(monkeypatch, fields=False, additional_fields=["Effort"])
        effort = bench.jira.add_custom_field(10050, "Effort", f"{OF_USERS}:float", "number")
        bench.jira.add_issue("ENG-1", **{effort: 0.5})

        assert (await bench.asked("", sum_of="effort"))[-1].startswith("ENG, Effort: 0.5 (0 done, 0.0 %;")
        [refusal] = await bench.asked("", sum_of="story_points")
        assert "an administrator can add it to the additional fields" in refusal
        assert (await bench.records())[-1].failure is RefusalReason.INVALID_CONFIGURATION

    async def test_two_fields_stored_as_story_points_are_refused(self, bench: JiraAgileBench):
        bench.jira.add_custom_field(10099, "Story points", f"{OF_USERS}:float", "number")
        bench.add("ENG-1", points=5)

        assert "several fields called Story Points" in (await bench.asked("", sum_of="story_points"))[0]
        assert "Total: 1 ticket." in await bench.asked("")

    async def test_a_text_field_of_that_name_is_not_taken(self, bench: JiraAgileBench):
        bench.jira.add_custom_field(10099, "Story Points", f"{OF_USERS}:textfield", "string")
        bench.add("ENG-1", points=5)

        assert "ENG, Story Points: 5 story points" in (await bench.asked("", sum_of="story_points"))[-1]

    async def test_a_condition_asks_both_fields(self, bench: JiraAgileBench):
        await bench.asked("(cf[10046] > 5 OR cf[10016] > 5)")

        assert (
            "- More than 5 story points: (cf[10046] > 5 OR cf[10016] > 5). Without story points: "
            "(cf[10046] is EMPTY AND cf[10016] is EMPTY)."
        ) in bench.model.prompts[-1][0].content

    async def test_no_board_is_asked(self, bench: JiraAgileBench):
        bench.fill()

        await bench.asked("sprint in openSprints()", sum_of="story_points", group_by=["sprint"])

        assert not any("agile" in request.url.path for request in bench.jira.requests)
        assert GREENHOPPER not in str([request.url for request in bench.jira.requests])


class TestRefusals:
    async def test_a_value_that_cannot_be_read_fails_the_sum_and_shows_in_a_row(self, bench: JiraAgileBench):
        bench.add("ENG-1", points=5)
        bench.jira.add_issue("ENG-2", **{bench.points: "many"})

        [refusal] = await bench.asked("", sum_of="story_points")

        assert refusal.startswith("No numbers by story_points are given, since they would be wrong: ENG-2: Jira ")
        rows = await bench.asked("", "find_tickets", columns=["story_points"])
        assert [row.rsplit(" | ", 1)[1] for row in rows[-2:]] == ["5", "could not be read"]

    async def test_points_are_no_group_and_no_part(self, bench: JiraAgileBench):
        for arguments in ({"group_by": ["points"]}, {"share_of": "story points=5"}):
            assert "They are added up with sum_of story_points" in (await bench.asked("", **arguments))[0]

    async def test_what_cannot_be_added_up(self, bench: JiraAgileBench):
        for wrong in ("sprint", "speed"):
            assert (await bench.asked("", sum_of=wrong))[0] == (
                f"sum_of cannot be {wrong}. It can be: story_points. Nothing was counted."
            )
        two = await bench.asked("", sum_of="story_points", group_by=["type", "sprint"])
        assert two == ["sum_of takes at most one group_by field. Nothing was counted."]
