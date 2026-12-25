"""The tools on a Jira with sprints and story points, as Jira Cloud has them on a new site."""

import re
from typing import Any

import pytest

from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tool_bench import JiraToolBench

GREENHOPPER = "com.pyxis.greenhopper.jira"
OF_USERS = "com.atlassian.jira.plugin.system.customfieldtypes"


class JiraAgileBench(JiraToolBench):
    """Sprint A is closed, sprint B runs and sprint C is planned. ENG estimates in Story Points."""

    A = {
        "id": 71,
        "name": "Sprint A",
        "state": "closed",
        "startDate": "2026-07-13T07:00:00.000Z",
        "endDate": "2026-07-24T07:00:00.000Z",
        "completeDate": "2026-07-27T07:00:00.000Z",
        "goal": "",
    }
    B = {
        "id": 72,
        "name": "Sprint B",
        "state": "active",
        "startDate": "2026-08-03T07:00:00.000Z",
        "endDate": "2026-08-14T07:00:00.000Z",
        "goal": "A quick\nstart page",
    }
    C = {"id": 73, "name": "Sprint C", "state": "future"}

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str = "cloud", fields: bool = True, **config: Any
    ) -> None:
        super().__init__(monkeypatch, deployment, **config)
        if fields:
            self.sprint = self.jira.add_custom_field(10020, "Sprint", f"{GREENHOPPER}:gh-sprint", "array", "json")
            self.points = self.jira.add_custom_field(10046, "Story Points", f"{OF_USERS}:float", "number")
            self.estimate = self.jira.add_custom_field(
                10016, "Story point estimate", f"{GREENHOPPER}:jsw-story-points", "number"
            )

    def add(self, key: str, *sprints: dict[str, Any], points: float | None = None, done: bool = False, **more: Any):
        """One ticket."""
        fields = {self.sprint: list(sprints) or None, self.points: points, **more}
        return self.jira.add_issue(key, status={"name": "Done" if done else "To Do"}, **fields)

    def fill(self) -> None:
        """Of 5 points in A 3 are done; of 11 in B 2 are done and one ticket has none; ENG-2 was carried over."""
        self.add("ENG-1", self.A, points=3, done=True)
        self.add("ENG-2", self.A, self.B, points=2)
        self.add("ENG-3", self.B, points=2, done=True)
        self.add("ENG-4", self.B, points=7)
        self.add("ENG-5", self.B)
        self.add("ENG-6", points=5)

    async def asked(
        self, condition: str, tool: str = "count_tickets", question: str = "", **arguments: Any
    ) -> list[str]:
        """The lines of a call whose request the query model turned into this condition. Without a question the user
        calls every number in it an id, without which it is refused. Corrected, the model writes the same again."""
        numbers = ", ".join(re.findall(r"(?<![\w\[])\d+", condition))
        await self.ask(question or f"Tickets of the sprint ids {numbers}")
        self.model._answers.clear()
        self.writes(*[condition] * self.config.max_query_attempts)
        return (await self.call(tool, **{"request": "tickets", **arguments})).split("\n")
