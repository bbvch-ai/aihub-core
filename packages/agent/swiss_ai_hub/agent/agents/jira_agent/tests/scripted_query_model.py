"""The query model as a script: each reading or failure in turn, every prompt it was sent kept."""

from typing import Any

from llama_index.core.base.llms.types import ChatMessage

from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading


class ScriptedQueryModel:
    def __init__(self, *answers: JqlReading | Exception):
        self._answers = list(answers)
        self.prompts: list[list[ChatMessage]] = []
        self.max_tokens: int | None = None

    async def astructured_predict(self, output_cls: type, prompt: Any, **_: Any) -> JqlReading:
        self.prompts.append(prompt.format_messages())
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
