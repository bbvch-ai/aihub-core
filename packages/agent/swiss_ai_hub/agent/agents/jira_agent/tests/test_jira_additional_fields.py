"""Fields the administrator names: how a name becomes a field, what a call can do with each kind, and that a name that
does not work stops only the call that uses it."""

from typing import Any

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import (
    ConversationContextualizedEvent,
    LLMStopEvent,
    RefusalReason,
    RefusalStopEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraMalformedAnswerError, JiraSearchSession
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.agent.agents.jira_agent.jira_agent import JiraAgent
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_tools import JiraTools
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import GREENHOPPER, OF_USERS, JiraAgileBench
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_loop_bench import JiraLoopBench
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext

pytestmark = pytest.mark.asyncio
ANNA = {"accountId": "a-1", "displayName": "Anna Bär"}
JAN = {"accountId": "a-2", "displayName": "Jan Test"}


def _bench(monkeypatch: pytest.MonkeyPatch, *names: str, **more: Any) -> JiraAgileBench:
    return JiraAgileBench(monkeypatch, additional_fields=list(names), **more)


async def _found(bench: JiraAgileBench) -> JiraExtraFields:
    await bench.ask("A question")
    return await JiraExtraFields.load(bench.run_context)


class TestNames:
    @pytest.mark.parametrize("name", ["Aufwand", "effort", " Effort ", "customfield_10050", "cf[10050]"])
    async def test_every_name_of_a_field_finds_it_and_a_condition_has_its_id(
        self, monkeypatch: pytest.MonkeyPatch, name: str
    ):
        bench = _bench(monkeypatch, name)
        effort = bench.jira.add_custom_field(10050, "Effort", f"{OF_USERS}:float", "number", shown_as="Aufwand")
        bench.jira.add_issue("ENG-1", **{effort: 3})

        lines = await bench.asked("cf[10050] > 2", sum_of=name)

        assert lines[-1].startswith("ENG, Aufwand: 3 (0 done")
        assert "a number, e.g. cf[10050] > 5." in bench.model.prompts[-1][0].content

    async def test_what_does_not_work_stops_only_its_own_call(self, monkeypatch: pytest.MonkeyPatch):
        bench = _bench(monkeypatch, "Efort", "Team", "Hidden", "Twice", "Effort")
        effort = bench.jira.add_custom_field(10050, "Effort", f"{OF_USERS}:float", "number")
        bench.jira.add_custom_field(10051, "Team", "com.example:team", "any")
        bench.jira.add_custom_field(10052, "Hidden", f"{OF_USERS}:float", "number", searchable=False)
        for number in (10053, 10054):
            bench.jira.add_custom_field(number, "Twice", f"{OF_USERS}:float", "number")
        bench.jira.add_issue("ENG-1", **{effort: 3})

        found = await _found(bench)

        assert list(found.broken) == ["Efort", "Team", "Hidden", "Twice"]
        assert "Effort: 3\n" in await bench.call("read_tickets", keys=["ENG-1"])
        assert "Total: 1 ticket." in await bench.asked("")
        for name, reason in {
            "Efort": 'the additional field "Efort", but this Jira has no field of that name',
            "Team": "holds values of a kind this assistant cannot read",
            "hidden": "Jira does not allow searching by the additional field",
            "twice": 'several fields called "Twice"',
        }.items():
            [refusal] = await bench.asked("", group_by=[name])
            assert reason in refusal
            record = (await bench.records())[-1]
            assert (record.failure, record.always_said) == (RefusalReason.INVALID_CONFIGURATION, True)
            assert record.sentence in refusal

    @pytest.mark.parametrize("condition", ["project = ENG AND Efort > 3", '"Team lead" = "x"'])
    @pytest.mark.parametrize("known_to_jira", [True, False])
    async def test_a_condition_with_one_says_why_instead_of_what_jira_says(
        self, monkeypatch: pytest.MonkeyPatch, condition: str, known_to_jira: bool
    ):
        bench = _bench(monkeypatch, "Efort", "Team Lead")
        bench.jira.add_issue("ENG-1")
        if not known_to_jira:
            bench.jira.unknown_jql_fields |= {"efort", "team lead"}
        await bench.ask("A question")
        bench.writes(*[condition] * bench.config.max_query_attempts)

        text = await bench.call("count_tickets", request="tickets")

        assert text.startswith("Nothing was read. Tell the user: This assistant is set up to use the additional field")
        assert (await bench.records())[-1].failure is RefusalReason.INVALID_CONFIGURATION

    async def test_a_query_model_that_never_writes_a_condition_ends_as_before(self, monkeypatch: pytest.MonkeyPatch):
        bench = _bench(monkeypatch, "Efort")
        await bench.ask("A question")
        bench.model._answers += [ValueError("no JSON")] * bench.config.max_query_attempts

        await bench.call("count_tickets", request="tickets")

        assert (await bench.records())[-1].failure is RefusalReason.INVALID_QUERY

    async def test_an_invented_name_gets_the_valid_ones(self, monkeypatch: pytest.MonkeyPatch):
        bench = _bench(monkeypatch, "Effort")
        bench.jira.add_custom_field(10050, "Effort", f"{OF_USERS}:float", "number")
        bench.jira.add_custom_field(10051, "Secret of others", f"{OF_USERS}:float", "number")

        [groups] = await bench.asked("", group_by=["velocity"])
        [columns] = await bench.asked("", "find_tickets", columns=["velocity"])

        assert groups.endswith("epic, sprint, Effort. Nothing was read.")
        assert columns.endswith("parent, sprint, story_points, Effort. Nothing was read.")
        assert "Secret" not in groups + columns

    async def test_a_field_named_like_one_every_jira_has_is_asked_for_by_its_id(self, monkeypatch: pytest.MonkeyPatch):
        bench = _bench(monkeypatch, "Priority")
        own = bench.jira.add_custom_field(10050, "Priority", f"{OF_USERS}:select", "option")
        bench.jira.add_issue("ENG-1", priority={"name": "High"}, **{own: {"value": "P1"}})

        assert (await bench.asked("", group_by=["priority"]))[-1] == "- High: 1 (all, 100 %)"
        assert (await bench.asked("", group_by=["customfield_10050"]))[-1] == "- P1: 1 (all, 100 %)"
        assert '- customfield_10050: "Priority", a choice' in (await _found(bench)).for_loop

    @pytest.mark.parametrize("name", ["Labels", "Fix versions", "components"])
    async def test_also_one_named_like_a_column(self, monkeypatch: pytest.MonkeyPatch, name: str):
        """The tools list `labels` as a column, which must stay the one every Jira has."""
        bench = _bench(monkeypatch, name)
        own = bench.jira.add_custom_field(10050, name, f"{OF_USERS}:select", "option")
        bench.jira.add_issue("ENG-1", **{own: {"value": "Mine"}})

        rows = await bench.asked("", "find_tickets", columns=[name, "customfield_10050"])

        assert rows[-1].endswith(" | - | Mine")
        assert f'- customfield_10050: "{name}", a choice' in (await _found(bench)).for_loop

    async def test_an_administrators_name_wins_over_a_spelling(self, monkeypatch: pytest.MonkeyPatch):
        bench = _bench(monkeypatch, "Release")
        own = bench.jira.add_custom_field(10050, "Release", f"{OF_USERS}:select", "option")
        bench.jira.add_issue("ENG-1", **{own: {"value": "Spring"}})

        assert (await bench.asked("", group_by=["release"]))[-1] == "- Spring: 1 (all, 100 %)"

    async def test_one_name_in_two_projects(self, monkeypatch: pytest.MonkeyPatch):
        """A field of a project outside the profile is ignored; it would make the name unclear."""
        bench = _bench(monkeypatch, "Effort", "Size")
        for number, project in ((10050, "ENG"), (10051, "OPS"), (10052, "SEC")):
            bench.jira.add_custom_field(number, "Effort", f"{OF_USERS}:float", "number", project=project)
            bench.jira.add_custom_field(number + 10, "Size", f"{OF_USERS}:select", "option", project=project)
        bench.jira.add_issue("ENG-1", customfield_10050=3, customfield_10060={"value": "L"})
        bench.jira.add_issue("OPS-1", customfield_10051=5, customfield_10061={"value": "L"})

        sums = await bench.asked("", sum_of="Effort")
        groups = await bench.asked("", group_by=["size"])
        share = await bench.asked("", share_of="size=l")
        rows = await bench.asked("", "find_tickets", columns=["Size"])

        assert [line.split(" (")[0] for line in sums[-2:]] == ["ENG, Effort: 3", "OPS, Effort: 5"]
        assert groups[-2:] == ["- L (ENG): 1", "- L (OPS): 1"]
        assert "Share of Size=L (ENG) or L (OPS) in the whole selection: 2 of 2 (100.0 %)." in share
        assert [row.rsplit(" | ", 1)[1] for row in rows[-2:]] == ["L", "L"]
        rules = bench.model.prompts[-1][0].content
        assert "- Effort of ENG: a number, e.g. cf[10050] > 5.\n- Effort of OPS: a number, e.g. cf[10051] > 5." in rules


class TestKinds:
    @pytest.mark.parametrize(
        ("value_type", "items", "values", "groups", "cell"),
        [
            ("number", None, [0.5, 0.5], ["- 0.5: 2 (all, 100 %)"], "0.5"),
            ("string", None, ["One\ntwo", "x" * 150], ["- One two: 1", f"- {'x' * 100}…: 1"], "One two"),
            ("option", None, [{"value": "A", "child": {"value": "B"}}] * 2, ["- A / B: 2 (all, 100 %)"], "A / B"),
            (
                "array",
                "option",
                [[{"value": "A"}, {"value": "B"}], [{"value": "A"}]],
                ["- A: 2 (all, 100 %)", "- B: 1 (1 fewer than the highest)"],
                "A, B",
            ),
            ("date", None, ["2026-08-01", "2026-08-31"], ["- 2026-08: 2 (all, 100 %)"], "2026-08-01"),
            (
                "datetime",
                None,
                ["2026-08-31T23:30:00.000+0000"] * 2,
                ["- 2026-09: 2 (all, 100 %)"],
                "2026-09-01 01:30",
            ),
            ("user", None, [ANNA, JAN], ["- Anna Bär: 1", "- Jan Test: 1"], "Anna Bär"),
        ],
    )
    async def test_groups_and_cells(
        self,
        monkeypatch: pytest.MonkeyPatch,
        value_type: str,
        items: str | None,
        values: list[Any],
        groups: list[str],
        cell: str,
    ):
        bench = _bench(monkeypatch, "Extra")
        field = bench.jira.add_custom_field(10050, "Extra", f"{OF_USERS}:any", value_type, items)
        for number, value in enumerate(values, start=1):
            bench.jira.add_issue(f"ENG-{number}", **{field: value})

        assert (await bench.asked("", group_by=["extra"]))[-len(groups) :] == groups
        rows = await bench.asked("", "find_tickets", columns=["extra"])
        assert rows[-2].endswith(f" | {cell}")
        assert ("Times are in the time zone Europe/Zurich." in rows) == value_type.startswith("date")

    async def test_the_epic_link_of_data_center_is_a_text(self, monkeypatch: pytest.MonkeyPatch):
        bench = _bench(monkeypatch, "Epic Link", deployment="data_center")
        link = bench.jira.add_custom_field(10014, "Epic Link", f"{GREENHOPPER}:gh-epic-link", "any")
        bench.jira.add_issue("ENG-1", **{link: "ENG-50"})

        assert (await bench.asked("", group_by=["Epic Link"]))[-1] == "- ENG-50: 1 (all, 100 %)"

    async def test_tickets_without_a_value(self, monkeypatch: pytest.MonkeyPatch):
        bench = _bench(monkeypatch, "Size")
        size = bench.jira.add_custom_field(10050, "Size", f"{OF_USERS}:select", "option")
        bench.jira.add_issue("ENG-1", **{size: {"value": "L"}})
        bench.jira.add_issue("ENG-2")

        lines = await bench.asked("", group_by=["size"])
        assert "Without a value of Size: 1 ticket." in lines
        assert not any("Tickets by how many" in line for line in lines)

    @pytest.mark.parametrize("written", ["cf[10050]", "Reviewer", '"Reviewer[Shown type]"'])
    async def test_a_person_is_grouped_by_never_searched_for(self, monkeypatch: pytest.MonkeyPatch, written: str):
        bench = _bench(monkeypatch, "Reviewer")
        reviewer = bench.jira.add_custom_field(10050, "Reviewer", f"{OF_USERS}:userpicker", "user")
        bench.jira.add_issue("ENG-1", **{reviewer: ANNA})

        [refusal] = await bench.asked(f'{written} = "Anna"')

        assert refusal.startswith("Nothing was selected: tickets cannot be asked for by a person in Reviewer")
        assert "with Reviewer in group_by of count_tickets" in refusal
        assert (await bench.asked(f"{written} is not EMPTY", group_by=["reviewer"]))[-1].startswith("- Anna Bär: 1")


class TestTheLoop:
    async def test_a_person_in_typed_jql_is_used_with_a_note(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, additional_fields=["Reviewer"])
        reviewer = bench.jira.add_custom_field(10050, "Reviewer", f"{OF_USERS}:userpicker", "user")
        bench.jira.add_issue("ENG-1", **{reviewer: ANNA})
        bench.turn_of([("count_tickets", {"typed_jql": "JQL-1"})], "One ticket.")

        stop = await bench.run('How many tickets does project = ENG AND Reviewer = "Anna" find?')

        [note] = stop.notes
        assert 'Reviewer = "Anna"' in note

    async def test_the_model_is_told_the_names_and_the_ones_that_do_not_work(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, additional_fields=["Effort", "Efort", "Reviewer"])
        bench.jira.add_custom_field(10050, "Effort", f"{OF_USERS}:float", "number")
        bench.jira.add_custom_field(10051, "Reviewer", f"{OF_USERS}:userpicker", "user")
        bench.turn_of("Hello.")

        await bench.run("Hello")

        assert (
            "\nAdditional fields, for columns, group_by and request:\n- Effort: a number, also for sum_of\n"
            "- Reviewer: a person, not for request\n"
            "Additional fields that do not work, so a call with one is refused: Efort.\n"
        ) in bench.model.decisions[-1][0].content

    async def test_without_additional_fields_nothing_is_said(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch)
        bench.turn_of("Hello.")

        await bench.run("Hello")

        assert "Additional field" not in bench.model.decisions[-1][0].content

    async def test_the_field_list_is_read_once_for_an_answer(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ):
        bench = JiraLoopBench(monkeypatch, additional_fields=["Efort"])
        bench.jira.add_issue("ENG-1")
        bench.writes("", "")
        count = ("count_tickets", {"request": "all"})
        bench.turn_of([count, count], "1 ticket.")

        stop = await bench.run("How many tickets?")

        assert (type(stop), stop.notes) == (LLMStopEvent, [])
        assert sum(request.url.path.endswith("/api/2/field") for request in bench.jira.requests) == 1
        assert "The additional field 'Efort' of the profile does not work" in caplog.text

    async def test_all_tickets_at_once_never_asks_for_the_field_list(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, additional_fields=["Efort"], answer_mode="all_tickets")
        bench.jira.add_issue("ENG-1")
        bench.writes("project = ENG")
        bench.turn_of("1 ticket.")
        asked = ConversationContextualizedEvent(
            history=[ChatMessage(role=MessageRole.USER, content="How many?")], query="How many?"
        )
        shared = (bench.displayer, LocaleHandler("en"))

        query = await JiraAgent().write_query_step(asked, bench.config, *shared, user=fake_user())
        await JiraAgent().answer_step(query, asked, bench.config, bench.run_context, *shared, user=fake_user())

        assert bench.jira.requests
        assert not any(request.url.path.endswith("/api/2/field") for request in bench.jira.requests)

    async def test_a_question_that_needs_a_broken_field_names_it(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, additional_fields=["Efort"])
        bench.turn_of([("count_tickets", {"request": "all", "sum_of": "Efort"})], "I cannot add that up.")

        stop = await bench.run("What is the sum of Efort?")

        assert isinstance(stop, RefusalStopEvent)
        assert stop.reason == RefusalReason.INVALID_CONFIGURATION
        assert bench.text_of(stop).startswith("I cannot add that up.\n\nThis assistant is set up to use the additional")

    async def test_a_field_list_that_cannot_be_read_stops_only_calls_that_need_it(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ):
        async def unreadable(_: JiraSearchSession) -> Any:
            raise JiraMalformedAnswerError("The list of fields is no list.")

        monkeypatch.setattr(JiraSearchSession, "custom_fields", unreadable)
        bench = JiraLoopBench(monkeypatch, additional_fields=["Effort"])
        bench.jira.add_issue("ENG-1")
        bench.writes("")
        count, read = ("count_tickets", {"request": "all"}), ("read_tickets", {"keys": ["ENG-1"]})
        bench.turn_of([count, read], "1 ticket.")

        stop = await bench.run("How many tickets?")

        assert (type(stop), stop.notes) == (LLMStopEvent, [])
        assert JiraExtraFields.NOT_READ in bench.model.decisions[0][0].content
        assert bench.model.decisions[1][-1].content.endswith(JiraExtraFields.NOT_READ)
        assert caplog.text.count("did not hand over its list of fields") == 1

        bench.writes("sprint in openSprints()")
        needs = ({"sum_of": "story_points"}, {"group_by": ["sprint"]}, {"share_of": "Effort=3"}, {})
        bench.turn_of([("count_tickets", {"request": "all", **more}) for more in needs], "")
        stop = await bench.run("What is the sum?")

        assert (type(stop), stop.reason) == (RefusalStopEvent, RefusalReason.SOURCE_ANSWER_MALFORMED)
        assert bench.text_of(stop).startswith("Jira did not hand over its list of fields just now")
        assert [record.failure for record in await bench.records()] == [RefusalReason.SOURCE_ANSWER_MALFORMED] * 4

    async def test_the_tools_list_the_names(self, monkeypatch: pytest.MonkeyPatch):
        def listed(bench: JiraAgileBench) -> dict[str, dict[str, Any]]:
            context = ToolContext(agent_config=bench.config, displayer=bench.displayer, t=LocaleHandler("en"))
            tools = JiraTools(context).to_tool_list()
            return {tool.metadata.name: tool.metadata.get_parameters_dict() for tool in tools}

        plain = listed(JiraAgileBench(monkeypatch))
        more = listed(_bench(monkeypatch, "Story Points", "Effort", "Sprint"))

        same = listed(_bench(monkeypatch, "Priority", "Fix versions", "labels", "Story points"))
        points = listed(_bench(monkeypatch, "Points"))

        assert same == plain
        assert "'sprint', 'Points']" in str(points["count_tickets"]["properties"]["group_by"])
        assert "'month_resolved', 'sprint', 'Effort']" in str(more["count_tickets"]["properties"]["group_by"])
        assert "'sprint', 'story_points', 'Effort']" in str(more["find_tickets"]["properties"]["columns"])
        without = {name: str(schema).replace(", 'Effort'", "") for name, schema in more.items()}
        assert without == {name: str(schema) for name, schema in plain.items()}
