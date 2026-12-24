"""What a profile without a fixed filter gets from the tools, text for text. What code adds for a profile that sees only
some tickets must not change it."""

import json
from pathlib import Path
from typing import Any

import pytest

from swiss_ai_hub.agent.agents.jira_agent.tests.jira_agile_bench import JiraAgileBench

pytestmark = pytest.mark.asyncio
ANNA = {"accountId": "a-1", "displayName": "Anna Bär"}
JAN = {"accountId": "a-2", "displayName": "Jan Test"}
EXPECTED = Path(__file__).with_name("unfiltered_profile.json")
CALLS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "total": ("", "count_tickets", {}),
    "open": ("statusCategory != Done", "count_tickets", {}),
    "types": ("", "count_tickets", {"group_by": ["type"]}),
    "open_or_done": ("", "count_tickets", {"group_by": ["open_or_done"]}),
    "status_and_type": ("", "count_tickets", {"group_by": ["status", "type"]}),
    "labels_left_out": ("", "count_tickets", {"group_by": ["label"], "leave_out": ["gh-*"]}),
    "epics": ("", "count_tickets", {"group_by": ["epic"]}),
    "open_epics": ("statusCategory != Done", "count_tickets", {"group_by": ["epic"]}),
    "sprints": ("", "count_tickets", {"group_by": ["sprint"]}),
    "running_sprint": ("sprint in openSprints()", "count_tickets", {}),
    "points": ("", "count_tickets", {"sum_of": "story_points"}),
    "points_per_type": ("", "count_tickets", {"sum_of": "story_points", "group_by": ["type"]}),
    "share_of_bugs": ("", "count_tickets", {"share_of": "type=Bug", "group_by": ["fix_version"]}),
    "share_of_done": ("", "count_tickets", {"share_of": "open_or_done=done"}),
    "words": ("", "count_tickets", {"terms": ["login"], "group_by": ["type"]}),
    "closed_by_anna": ("", "count_tickets", {"change": "open_or_done=done", "changed_by": "Anna"}),
    "of_jan": ("", "count_tickets", {"assignee": "Jan"}),
    "list": ("", "find_tickets", {"columns": ["assignee", "sprint", "story_points", "parent"]}),
    "list_by_date": ("", "find_tickets", {"sort_by": "created", "terms": ["login"]}),
    "list_of_changes": ("", "find_tickets", {"change": "status"}),
    "nothing": ("", "find_tickets", {"terms": ["nowhere"], "terms_in": "comments"}),
}


def _fill(bench: JiraAgileBench) -> None:
    release = bench.jira.add_version("ENG", "2.0", release_date="2026-09-01")
    bench.jira.issue_types["ENG"] = ["Story", "Bug", "Epic", "Task"]
    epic = bench.jira.add_issue("ENG-9", summary="Checkout", issuetype={"name": "Epic", "hierarchyLevel": 1})
    parent = {
        "key": "ENG-9",
        "fields": {name: epic["fields"][name] for name in ("summary", "status", "issuetype")},
    }
    bug = {"name": "Bug"}
    bench.add("ENG-1", bench.A, points=3, done=True, summary="Login page", assignee=ANNA, parent=parent)
    bench.add("ENG-2", bench.A, bench.B, points=2, issuetype=bug, labels=["web", "gh-1"], parent=parent)
    bench.add("ENG-3", bench.B, points=0.5, done=True, issuetype=bug, assignee=JAN, fixVersions=[release])
    bench.add("OPS-1", labels=["gh-2"], fixVersions=[release], summary="Login again", assignee=JAN)
    bench.jira.add_change("ENG-1", "2026-07-20T08:00:00.000+0000", ANNA, ("status", "To Do", "Done"))
    bench.jira.add_change("ENG-2", "2026-07-21T08:00:00.000+0000", ANNA, ("status", "To Do", "Done"))
    bench.jira.add_change("ENG-2", "2026-07-22T08:00:00.000+0000", JAN, ("status", "Done", "To Do"))


@pytest.mark.parametrize("name", CALLS)
async def test_the_whole_result_is_as_before(monkeypatch: pytest.MonkeyPatch, name: str):
    bench = JiraAgileBench(monkeypatch)
    _fill(bench)
    condition, tool, arguments = CALLS[name]

    assert await bench.asked(condition, tool, **arguments) == json.loads(EXPECTED.read_text(encoding="utf-8"))[name]


async def test_a_single_ticket_is_as_before(monkeypatch: pytest.MonkeyPatch):
    bench = JiraAgileBench(monkeypatch)
    _fill(bench)
    await bench.ask("A question")

    text = await bench.call("read_tickets", keys=["ENG-9"], include=["related"])

    assert text.split("\n") == json.loads(EXPECTED.read_text(encoding="utf-8"))["epic"]
