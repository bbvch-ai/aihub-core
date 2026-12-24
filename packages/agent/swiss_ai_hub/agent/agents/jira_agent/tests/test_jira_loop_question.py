"""What the tools are told about the question."""

from datetime import UTC, date, datetime, tzinfo

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.jira import JiraTicketSearch

from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tool_bench import JiraToolBench

pytestmark = pytest.mark.asyncio


async def test_jira_decides_what_is_jql(monkeypatch: pytest.MonkeyPatch):
    bench = JiraToolBench(monkeypatch)
    bench.jira.unknown_jql_fields.add("nofield")

    question = await bench.ask("nofield = 1?", "How many match project = ENG?")

    assert question.messages == ["How many match project = ENG?", "nofield = 1?"]
    assert question.typed.conditions == {"JQL-1": "project = ENG"}
    assert (await JiraLoopQuestion.load(bench.run_context)).typed == question.typed


async def test_the_conversation_shows_placeholders_only(monkeypatch: pytest.MonkeyPatch):
    bench = JiraToolBench(monkeypatch)
    turns = [
        (MessageRole.USER, "How many match project = ENG?"),
        (MessageRole.ASSISTANT, "For project = ENG there are 3."),
        (MessageRole.USER, "And the bugs?"),
    ]
    history = [ChatMessage(role=role, content=text) for role, text in turns]
    async with JiraTicketSearch.session(bench.config.jira, bench.config.projects()) as session:
        question = await JiraLoopQuestion.of(history, session, [])

    first, answer, last = question.conversation(history)
    assert first.content.startswith("How many match [JQL-1]?\n\n[JQL-1] stands for")
    assert answer.content == "For [JQL-1] there are 3."
    assert last.content == "And the bugs?"


async def test_the_day_is_the_one_where_the_jira_account_is(monkeypatch: pytest.MonkeyPatch):
    """At 23:30 in London it is already tomorrow in Zurich."""

    class LateEvening(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            return datetime(2026, 8, 10, 22, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr("swiss_ai_hub.agent.agents.jira_agent.jira_loop_question.datetime", LateEvening)
    bench = JiraToolBench(monkeypatch)

    assert (await bench.ask("Which releases are late?")).today == date(2026, 8, 11)
