"""What the tools are told about the question."""

from datetime import UTC, date, datetime, tzinfo

import pytest

from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tool_bench import JiraToolBench

pytestmark = pytest.mark.asyncio


async def test_the_question_is_kept_for_the_tools(monkeypatch: pytest.MonkeyPatch):
    bench = JiraToolBench(monkeypatch)

    question = await bench.ask("Any bugs?", "How many match project = ENG\n  AND type = Bug?")

    assert (await JiraLoopQuestion.load(bench.run_context)).messages == question.messages
    assert question.holds("project = ENG AND type = Bug")
    assert question.holds("Any bugs")
    assert not question.holds("project = ENG AND type = bug")


async def test_the_day_is_the_one_where_the_jira_account_is(monkeypatch: pytest.MonkeyPatch):
    """At 23:30 in London it is already tomorrow in Zurich."""

    class LateEvening(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            return datetime(2026, 8, 10, 22, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr("swiss_ai_hub.agent.agents.jira_agent.jira_loop_question.datetime", LateEvening)
    bench = JiraToolBench(monkeypatch)

    assert (await bench.ask("Which releases are late?")).today == date(2026, 8, 11)
