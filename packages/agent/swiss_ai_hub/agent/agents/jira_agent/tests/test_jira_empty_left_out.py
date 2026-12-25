"""Asked for tickets "not in component A", Jira also leaves out all without a component, and nothing said so."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import JiraCustomField

from swiss_ai_hub.agent.agents.jira_agent.jira_empty_left_out import JiraEmptyLeftOut
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import JiraAgileBench

EFFORT = JiraExtraFields(
    named=[
        JiraExtraField(
            name="Effort",
            fields=[
                JiraCustomField(
                    id="customfield_10050", name="Effort", stored_name="Effort", names=["Effort"], kind="number"
                )
            ],
        )
    ]
)
LOOSE = 'type = Bug AND component != "Web" OR component is EMPTY'
CAN_BE_MISSING = 'can be missing here: Jira leaves them out for "not".'


@pytest.mark.parametrize(
    ("condition", "fields"),
    [
        ('component != "A"', ["component"]),
        ('labels not in ("a", "b")', ["labels"]),
        ('NOT priority = "High"', ["priority"]),
        ('type = Bug AND component != "A" AND fixVersion != "1.0"', ["component", "fixversion"]),
        ('NOT (component = "A" OR fixVersion = "1.0")', ["component", "fixversion"]),
        ('NOT (component = "A" AND fixVersion = "1.0")', ["component", "fixversion"]),
        ('(component != "A" OR component is EMPTY) AND fixVersion != "1.0"', ["fixversion"]),
        ('(component != "A" OR component is EMPTY) AND component != "B"', ["component"]),
        ('type = Bug OR component != "A"', ["component"]),
        ('(type = Bug AND component != "A") OR type = Story', ["component"]),
        ("sprint not in openSprints()", ["sprint"]),
        ("resolution not in (Fixed, Duplicate)", ["resolution"]),
        ('"Epic Link" != ENG-1 AND parent != ENG-2', ["parent"]),
        ('assignee != "Anna"', ["assignee"]),
        ('severity != "High"', ["severity"]),
        ("cf[10050] != 5", ["cf[10050]"]),
        ("NOT Effort > 5", ["effort"]),
    ],
)
def test_nothing_says_whether_empty_ones_are_meant(condition: str, fields: list[str]):
    assert list(JiraEmptyLeftOut.fields(condition, EFFORT)) == fields


@pytest.mark.parametrize(
    "condition",
    [
        "",
        'component != "A" OR component is EMPTY',
        'type = Bug AND (component = EMPTY OR component not in ("A", "B"))',
        'fixVersion not in ("1.0", "2.0") AND fixVersion is not EMPTY',
        'fixVersion not in (EMPTY, "1.0")',
        "NOT (fixVersion is EMPTY OR fixVersion in releasedVersions())",
        'NOT (component = "A" AND component is not EMPTY)',
        "sprint is EMPTY OR sprint not in (openSprints(), futureSprints())",
        "sprint = 72 AND sprint != 71",
        '(type = Bug AND component != "A") OR (type = Bug AND component is EMPTY)',
        '(cf[10050] != 5 OR "Effort" is EMPTY)',
        "resolution != Unresolved",
        "resolution != Fixed OR resolution = Unresolved",
        "component is not EMPTY",
        'status != Done AND type not in (Epic, "Sub-task") AND project != OPS AND statusCategory != Done',
        "issuetype not in subTaskIssueTypes() AND key != ENG-1",
        'status was not "In Progress"',
        'component = "A" AND NOT status = Done',
    ],
)
def test_the_condition_says_it_or_no_field_can_be_empty(condition: str):
    assert JiraEmptyLeftOut.fields(condition, EFFORT) == {}


@pytest.mark.parametrize(
    ("condition", "fields"),
    [
        ('type = Bug AND component != "A" OR component is EMPTY', ["component"]),
        ('component is EMPTY OR component != "A" AND type = Bug', ["component"]),
        ('type = Bug AND NOT component = "A" OR component is EMPTY', ["component"]),
        ('NOT (type != Bug OR component = "A") OR component is EMPTY', ["component"]),
        ('project = ENG AND (type = Bug AND component != "A" OR component is EMPTY)', ["component"]),
        ('type = Bug AND (component != "A" OR component is EMPTY)', []),
        ('(type = Bug AND component != "A") OR (type = Bug AND component is EMPTY)', []),
        (
            '(type = Bug AND (component != "A" OR component is EMPTY)) OR (type = Story AND (component != "B" OR '
            "component is EMPTY))",
            [],
        ),
        ('(component != "A" OR component is EMPTY) AND (fixVersion != "1.0" OR fixVersion is EMPTY)', []),
        (
            "statusCategory != Done AND issuetype not in subTaskIssueTypes() AND (sprint is EMPTY OR sprint not in "
            "(openSprints(), futureSprints()))",
            [],
        ),
        ("type = Bug OR component is EMPTY", []),
    ],
)
def test_brackets_that_were_forgotten(condition: str, fields: list[str]):
    assert JiraEmptyLeftOut.lacks_brackets(condition, EFFORT) == fields


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraAgileBench:
    bench = JiraAgileBench(monkeypatch)
    bench.fill()
    return bench


@pytest.mark.asyncio
class TestACall:
    async def test_the_condition_goes_back_once(self, bench: JiraAgileBench):
        stated = '(component != "A" OR component is EMPTY) AND (fixVersion != "1.0" OR fixVersion is EMPTY)'
        bench.jira.add_version("ENG", "1.0")
        await bench.ask("Tickets neither in component A nor in release 1.0")
        bench.writes('component != "A" AND fixVersion != "1.0"', stated)

        lines = (await bench.call("count_tickets", request="not component A, not release 1.0")).split("\n")

        assert lines[0].startswith(f"Tickets selected by: {stated}. ")
        assert CAN_BE_MISSING not in "\n".join(lines)
        assert len(bench.model.prompts) == 2
        correction = bench.model.prompts[1][-1].content
        assert "Nothing says whether tickets where the field is empty are meant: component, fixversion." in correction

    async def test_when_it_never_says_so_the_result_does(self, bench: JiraAgileBench):
        for tool in ("count_tickets", "find_tickets"):
            lines = await bench.asked('NOT (component = "A" OR cf[10046] = 5)', tool)

            assert f"Tickets without a component or a value of story points {CAN_BE_MISSING}" in lines

    @pytest.mark.parametrize(
        "corrected",
        [
            "type = Bug",
            '(component != "Web" OR component is EMPTY)',
            "component is EMPTY AND type = Bug",
            'type = Bug AND (component = "Web" OR component is EMPTY)',
        ],
    )
    async def test_the_first_condition_counts_when_the_corrected_one_lost_a_part(
        self, bench: JiraAgileBench, corrected: str
    ):
        first = 'type = Bug AND component != "Web"'
        await bench.ask("How many bugs are not in Web?")
        bench.writes(first, corrected)

        lines = (await bench.call("count_tickets", request="bugs not in component Web")).split("\n")

        assert lines[0].startswith(f"Tickets selected by: {first}. ")
        assert f"Tickets without a component {CAN_BE_MISSING}" in lines
        assert len(bench.model.prompts) == 2

    async def test_the_first_condition_counts_when_jira_refuses_the_corrected_ones(self, bench: JiraAgileBench):
        first = 'type = Bug AND component != "Web"'
        await bench.ask("How many bugs are not in Web?")
        bench.jira._unknown_values = lambda jql: ["Error in the JQL Query."] if "EMPTY" in jql else []
        bench.writes(first, f"{first} OR component is EMPTY)", f"({first} OR component EMPTY")

        lines = (await bench.call("count_tickets", request="bugs not in component Web")).split("\n")

        assert lines[0].startswith(f"Tickets selected by: {first}. ")
        assert f"Tickets without a component {CAN_BE_MISSING}" in lines
        assert len(bench.model.prompts) == 3

    @pytest.mark.parametrize("before", [[], ['type = Bug AND component != "Web"']])
    async def test_forgotten_brackets_go_back(self, bench: JiraAgileBench, before: list[str]):
        """In a first answer and in a corrected one."""
        stated = 'type = Bug AND (component != "Web" OR component is EMPTY)'
        await bench.ask("How many bugs are not in Web?")
        bench.writes(*before, LOOSE, stated)

        lines = (await bench.call("count_tickets", request="bugs not in component Web")).split("\n")

        assert lines[0].startswith(f"Tickets selected by: {stated}. ")
        assert "are meant: component." in bench.model.prompts[-1][-1].content
        assert len(bench.model.prompts) == len(before) + 2

    async def test_brackets_never_added_after_an_accepted_condition(self, bench: JiraAgileBench):
        first = 'type = Bug AND component != "Web"'
        await bench.ask("How many bugs are not in Web?")
        bench.writes(first, LOOSE, LOOSE)

        lines = (await bench.call("count_tickets", request="bugs not in component Web")).split("\n")

        assert lines[0].startswith(f"Tickets selected by: {first}. ")
        assert f"Tickets without a component {CAN_BE_MISSING}" in lines

    async def test_brackets_never_added_at_all_are_refused(self, bench: JiraAgileBench):
        await bench.ask("How many bugs are not in Web?")
        bench.writes(LOOSE, LOOSE, LOOSE)

        assert "Total:" not in await bench.call("count_tickets", request="bugs not in component Web")
        assert (await bench.records())[-1].failure == RefusalReason.INVALID_QUERY

    async def test_another_name_of_a_field_is_no_lost_part(self, bench: JiraAgileBench):
        stated = 'issuetype = "bug" AND (components != "Web" OR components is EMPTY)'
        await bench.ask("How many bugs are not in Web?")
        bench.writes('type = Bug AND component != "Web"', stated)

        lines = (await bench.call("count_tickets", request="bugs not in component Web")).split("\n")

        assert lines[0].startswith(f"Tickets selected by: {stated}. ")

    async def test_released_ones_left_out_need_no_empty_ones(self, bench: JiraAgileBench):
        bench.jira.add_version("ENG", "1.0", released=True)
        condition = 'fixVersion not in ("1.0") AND fixVersion is not EMPTY'

        lines = await bench.asked(condition)

        assert lines[0].startswith(f"Tickets selected by: {condition}. ")
        assert CAN_BE_MISSING not in "\n".join(lines)
        assert len(bench.model.prompts) == 1

    async def test_typed_jql_runs_as_typed_and_the_result_says_what_it_leaves_out(self, bench: JiraAgileBench):
        await bench.ask("How many match labels != web?")

        lines = (await bench.call("count_tickets", typed_jql="JQL-1")).split("\n")

        assert lines[0].startswith("Tickets selected by: labels != web. ")
        assert f"Tickets without a label {CAN_BE_MISSING}" in lines
        assert bench.model.prompts == []
