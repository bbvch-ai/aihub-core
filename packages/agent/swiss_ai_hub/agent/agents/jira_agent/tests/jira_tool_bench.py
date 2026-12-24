"""The tools as the loop calls them, on core's fake Jira and a scripted query model."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig, JiraTicketSearch
from swiss_ai_hub.core.jira.tests.unit.fake_jira import FakeJira
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_mode import JiraAnswerMode
from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_outcomes import JiraToolOutcomes
from swiss_ai_hub.agent.agents.jira_agent.jira_tools import JiraTools
from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading
from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource
from swiss_ai_hub.agent.agents.jira_agent.tests.in_memory_run_context import InMemoryRunContext
from swiss_ai_hub.agent.agents.jira_agent.tests.scripted_loop_model import ScriptedLoopModel
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext

TODAY = date(2026, 8, 10)


class JiraToolBench:
    """Two projects are permitted, ENG and OPS; SEC exists and is not."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, deployment: str = "cloud", **config: Any) -> None:
        site = "https://acme.atlassian.net" if deployment == "cloud" else "https://jira.example.com"
        self.jira = FakeJira(deployment=deployment, site=site, page_size=50)
        self.jira.install(monkeypatch)
        self.jira.projects |= {"ENG", "OPS", "SEC"}
        self.model = ScriptedLoopModel()
        self.run_context = InMemoryRunContext()
        self.displayer = EventDisplayer(
            publisher=AsyncMock(),
            topic_manager=Mock(get_subject_for_display_event_in_thread=Mock(return_value="agent.test.display")),
        )
        connection = JiraConnectionConfig(
            base_url=site,
            deployment=deployment,
            api_token="secret",
            **({"email": "bot@example.com"} if deployment == "cloud" else {}),
        )
        self.config = JiraAgentConfig(
            **{
                "agent_id": "jira-test",
                "name": LocaleString(en="Jira"),
                "description": LocaleString(en="Reads Jira."),
                "llm": LLMConfig(model_name="text-generation/gemma-4-31B-it"),
                "jira": connection,
                "project_keys": ["ENG", "OPS"],
                "answer_mode": JiraAnswerMode.STEP_BY_STEP,
                **config,
            }
        )
        monkeypatch.setattr(LLMConfig, "cost_reporting_llm", self._cost_reporting_llm)
        monkeypatch.setattr(LLMConfig, "token_counter", property(lambda _: str.split))
        monkeypatch.setattr(
            LLMConfig, "get_model_info", lambda _: {"model_info": {"max_input_tokens": 91824, "supports_vision": True}}
        )

    @asynccontextmanager
    async def _cost_reporting_llm(self, *_: Any, **__: Any) -> AsyncIterator[ScriptedLoopModel]:
        yield self.model

    async def ask(self, *messages: str) -> JiraLoopQuestion:
        """The user's messages, oldest first, as the start of the loop keeps them."""
        history = [ChatMessage(role=MessageRole.USER, content=message) for message in messages]
        async with JiraTicketSearch.session(self.config.jira, self.config.projects()) as session:
            question = await JiraLoopQuestion.of(history, session, [])
            names, fields = self.config.additional_field_names(), await session.custom_fields()
            profile = await JiraProfileFilter.read(self.config.mandatory_filter, session)
            extra = JiraExtraFields.of(names, fields, JiraFieldName.every_name(), LocaleHandler("en"))
        await extra.keep(self.run_context)
        await profile.keep(self.run_context)
        await question.model_copy(update={"today": TODAY}).keep(self.run_context)
        self.jira.requests.clear()
        self.jira.validated.clear()
        return question

    def writes(self, *conditions: str) -> None:
        """What the query model answers next, call by call."""
        self.model._answers += [JqlReading(condition=condition, source=JqlSource.GENERATED) for condition in conditions]

    async def call(self, tool: str, **arguments: Any) -> str:
        """Without a question before it, the profile's filter leaves both sides."""
        if await self.run_context.get(JiraProfileFilter.KEY) is None:
            await JiraProfileFilter(text=self.config.mandatory_filter).keep(self.run_context)
        tools = JiraTools(
            ToolContext(
                agent_config=self.config,
                displayer=self.displayer,
                t=LocaleHandler("en"),
                user=fake_user(),
                run_context=self.run_context,
            )
        )
        return await getattr(tools, tool)(**arguments)

    async def records(self) -> list[JiraCallRecord]:
        return (await JiraToolOutcomes.load(self.run_context)).records

    def loaded_fields(self) -> list[set[str]]:
        """The fields asked for by every search for tickets."""
        searches = [dict(request.url.params) for request in self.jira.requests if "/search" in request.url.path]
        return [set(params["fields"].split(",")) for params in searches if params.get("maxResults") != "0"]
