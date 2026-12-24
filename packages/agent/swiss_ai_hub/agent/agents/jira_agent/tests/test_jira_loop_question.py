"""What the tools are told about the question."""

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
