"""Every combination of what `count_tickets` can group by, add up and give a share of: a result or a refusal that says
why, never a call that breaks off."""

from typing import Any, get_args

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_tools import Group
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import OF_USERS, JiraAgileBench

pytestmark = pytest.mark.asyncio
ANNA = {"accountId": "a-1", "displayName": "Anna Bär"}
JAN = {"accountId": "a-2", "displayName": "Jan Test"}
ADDITIONAL = {
    "Effort": ("float", "number", 3, "3"),
    "Customer": ("textfield", "string", "Acme", "Acme"),
    "Size": ("select", "option", {"value": "L"}, "L"),
    "Go-live": ("datepicker", "date", "2026-08-01", "2026-08"),
    "Reviewer": ("userpicker", "user", JAN, "Jan Test"),
}
VALUES = {
    "project": "ENG",
    "type": "Bug",
    "status": "Done",
    "open_or_done": "done",
    "priority": "High",
    "resolution": "Fixed",
    "label": "ui",
    "component": "Shop",
    "fix_version": "1.0",
    "assignee": "Anna Bär",
    "reporter": "Jan Test",
    "changed_by": "Anna Bär",
    "month_created": "2026-07",
    "month_resolved": "2026-08",
    "epic": "ENG-9",
    "sprint": "Sprint A",
    **{name: value for name, (*_, value) in ADDITIONAL.items()},
}
SUMS = ["story_points", "Effort"]


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraAgileBench:
    """Three tickets have every value, one of them also a second one, and two have none that can be missing."""
    bench = JiraAgileBench(monkeypatch, additional_fields=list(ADDITIONAL))
    own = {
        bench.jira.add_custom_field(10050 + number, name, f"{OF_USERS}:{kind}", value_type): value
        for number, (name, (kind, value_type, value, _)) in enumerate(ADDITIONAL.items())
    }
    for version in ("1.0", "2.0"):
        bench.jira.add_version("ENG", version)
    epic = {"key": "ENG-9", "fields": {"summary": "Checkout", "issuetype": {"name": "Epic", "hierarchyLevel": 1}}}
    whole = {
        "issuetype": {"name": "Bug"},
        "priority": {"name": "High"},
        "resolution": {"name": "Fixed"},
        "assignee": ANNA,
        "reporter": JAN,
        "created": "2026-07-01T08:00:00.000+0000",
        "resolutiondate": "2026-08-03T08:00:00.000+0000",
        "parent": epic,
        **own,
    }
    for number, (sprints, labels) in enumerate([([bench.A], ["ui"]), ([bench.A, bench.B], ["ui", "api"])], start=1):
        parts = {"components": [{"name": "Shop"}], "fixVersions": [{"name": "1.0"}, {"name": "2.0"}][:number]}
        bench.add(f"ENG-{number}", *sprints, points=number, done=True, labels=labels, **parts, **whole)
    bench.add("OPS-1", bench.B, points=5, assignee=JAN)
    bench.add("OPS-2")
    for key, author in (("ENG-1", ANNA), ("ENG-1", JAN), ("ENG-2", ANNA), ("OPS-1", JAN), ("OPS-2", None)):
        bench.jira.add_change(key, "2026-08-03T10:00:00.000+0000", author, ("status", "To Do", "Done"))
    return bench


async def _reason(bench: JiraAgileBench, condition: str = "", **arguments: Any) -> tuple[RefusalReason | None, str]:
    """Why a call gave no number, None for a result, and its text."""
    named = [*arguments.get("group_by", []), arguments.get("share_of", "")]
    if any(name.startswith("changed_by") for name in named):
        arguments["change"] = "status"
    text = "\n".join(await bench.asked(condition, **arguments))
    return (await bench.records())[-1].failure, text


async def test_no_field_is_forgotten_here(bench: JiraAgileBench):
    await bench.ask("A question")
    extra = await JiraExtraFields.load(bench.run_context)

    assert set(VALUES) == {*get_args(Group), *extra.group_names}


@pytest.mark.parametrize("rows", VALUES)
class TestEveryCombination:
    @pytest.mark.parametrize("condition", ["", "sprint in openSprints()"])
    async def test_two_groups(self, bench: JiraAgileBench, rows: str, condition: str):
        for columns in VALUES:
            reason, text = await _reason(bench, condition, group_by=[rows, columns])

            assert reason is None, (columns, text)
            title = f"Tickets per {rows}" + ("" if rows == columns else f" (rows) and {columns} (columns):")
            assert title in text

    async def test_a_sum_per_group(self, bench: JiraAgileBench, rows: str):
        for summed in SUMS:
            reason, text = await _reason(bench, group_by=[rows], sum_of=summed)
            assert reason is None, (summed, text)

            reason, text = await _reason(bench, group_by=[rows, "type" if rows != "type" else "label"], sum_of=summed)
            assert (reason, text) == (
                RefusalReason.INVALID_QUERY,
                "sum_of takes at most one group_by field. Nothing was counted.",
            )

    async def test_a_share_of_tickets_and_of_points(self, bench: JiraAgileBench, rows: str):
        """In total, and within each value of every field."""
        for share, value in VALUES.items():
            for summed in (None, *SUMS):
                reason, text = await _reason(bench, share_of=f"{share}={value}", group_by=[rows], sum_of=summed)
                assert reason is None, (share, summed, text)
                assert "hare of" in text

    async def test_story_points_are_no_group_and_no_part(self, bench: JiraAgileBench, rows: str):
        for arguments in (
            {"group_by": [rows, "story_points"]},
            {"group_by": ["story_points", rows]},
            {"group_by": [rows], "share_of": "story_points=2"},
            {"group_by": ["story_points"], "share_of": f"{rows}={VALUES[rows]}"},
        ):
            reason, text = await _reason(bench, **arguments)

            assert reason is RefusalReason.INVALID_QUERY
            assert "They are added up with sum_of story_points" in text
