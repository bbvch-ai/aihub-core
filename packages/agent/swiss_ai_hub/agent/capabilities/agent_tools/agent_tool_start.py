from typing import Annotated, Any

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from pydantic import ValidationError
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.events.agent import ResponseSchemaValidator, StartEvent, UserMessageEvent

from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_arguments import AgentToolArguments
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agent import OfferedAgent


class AgentToolStart:
    """The start event a model's call sends the agent it asks, built only from arguments that fit the tool.

    A structured agent's event is rebuilt by its name, as the API does for its own callers: the asking agent rarely
    has the asked agent's event class, and the asked agent turns it back into its own class when it arrives."""

    @staticmethod
    def for_call(
        offered: OfferedAgent,
        arguments: Annotated[dict[str, Any], "What the model passed"],
        user: UserIdentity,
        locale: str,
    ) -> StartEvent:
        """Raises `ValueError` naming every argument that does not fit, so nothing is sent. Only the inputs the schema
        names are kept: the fields a server fills in (the user, the delegation, the event id) are never the model's."""
        if not offered.is_structured:
            message = AgentToolStart._message(arguments)
            return UserMessageEvent(
                user=user, locale=locale, messages=[ChatMessage(role=MessageRole.USER, content=message)]
            )
        errors = ResponseSchemaValidator.errors(offered.input_schema, arguments)
        problems = [f"{error.json_path}: {error.message}" for error in errors]
        if problems:
            raise ValueError("; ".join(problems))
        try:
            inputs = offered.input_schema.get("properties", {})
            return StartEvent.deserialize_event(
                {
                    **{name: value for name, value in arguments.items() if name in inputs},
                    "user": user,
                    "locale": locale,
                    "_event_name": offered.event_name,
                    "_parent_event_names": offered.event_parents,
                }
            )
        except ValidationError as error:
            raise ValueError(str(error)) from error

    @staticmethod
    def _message(arguments: dict[str, Any]) -> str:
        try:
            return AgentToolArguments.model_validate(arguments).message
        except ValidationError as error:
            raise ValueError(str(error)) from error
