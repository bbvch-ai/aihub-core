"""The query model as a script: each reading or failure in turn, or a reading made from the prompt, every prompt it was
sent kept."""

from collections.abc import Callable
from typing import Any

from llama_index.core.base.llms.types import ChatMessage

from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading


class ScriptedQueryModel:
    def __init__(self, *answers: JqlReading | BaseException | Callable[[list[ChatMessage]], JqlReading]):
        self._answers = list(answers)
        self.prompts: list[list[ChatMessage]] = []
        self.max_tokens: int | None = None

    async def astructured_predict(self, output_cls: type, prompt: Any, **_: Any) -> JqlReading:
        messages = prompt.format_messages()
        self.prompts.append(messages)
        answer = self._answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer if isinstance(answer, JqlReading) else answer(messages)
