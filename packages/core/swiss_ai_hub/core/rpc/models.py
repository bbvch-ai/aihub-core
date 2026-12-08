from typing import Annotated, Any, ClassVar, Self

from pydantic import BaseModel, Field

from swiss_ai_hub.core.events.discovery.event_specs import EventSpecs
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class FetchAgentConfigRequest(BaseModel):
    """Request to fetch agent configuration."""

    agent_class: Annotated[str, Field(description="Agent class name")]
    agent_id: Annotated[str, Field(description="Agent instance ID")]


class FetchAgentConfigResponse(BaseModel):
    """Response containing agent configuration."""

    agent_class: Annotated[str, Field(description="Agent class name")]
    agent_id: Annotated[str, Field(description="Agent instance ID")]
    config: Annotated[dict[str, Any], Field(description="Agent configuration values")]
    found: Annotated[bool, Field(description="Whether config was found")] = True
    error: Annotated[str | None, Field(description="Error message if failed")] = None


class FetchProcessConfigRequest(BaseModel):
    """Request to fetch process configuration."""

    process_class: Annotated[str, Field(description="Process class name")]
    process_id: Annotated[str, Field(description="Process instance ID")]


class FetchProcessConfigResponse(BaseModel):
    """Response containing process configuration."""

    process_class: Annotated[str, Field(description="Process class name")]
    process_id: Annotated[str, Field(description="Process instance ID")]
    config: Annotated[dict[str, Any], Field(description="Process configuration values")]
    found: Annotated[bool, Field(description="Whether config was found")] = True
    error: Annotated[str | None, Field(description="Error message if failed")] = None


class ListCallableAgentsRequest(BaseModel):
    """Request for the agent profiles that are online, for an agent offering them to its model as tools."""


_ANNOTATIONS = frozenset({"title", "description", "default", "examples"})


class CallableStartEvent(BaseModel):
    """
    A start event an online agent accepts, reduced to what an asking agent needs to offer it as a tool.

    Only an event a model can fill in itself carries its input schema: not a chat message (a chat agent is offered a
    message instead), not a schedule (it takes no inputs), and none whose API input the event converts itself, such as
    files sent inline. Sending every schema for every class made the answer outgrow the broker's payload limit.
    """

    CHAT_START_EVENT: ClassVar[str] = "UserMessageEvent"
    SCHEDULED_START_EVENT: ClassVar[str] = "CronStartEvent"

    event_name: Annotated[str, Field(description="The start event's name")]
    event_parents: Annotated[list[str], Field(description="The names of the classes it derives from")] = []
    purpose: Annotated[str | None, Field(description="The event's own description: what starting with it does")] = None
    input_schema: Annotated[
        dict[str, Any] | None,
        Field(description="What a model fills in to start the agent with it; None for an event a model cannot fill"),
    ] = None

    @property
    def is_fillable(self) -> bool:
        return self.input_schema is not None

    @classmethod
    def from_specs(cls, spec: EventSpecs) -> Self:
        names = {spec.event_name, *spec.event_parents}
        fillable = (
            spec.api_input_schema is not None
            and not {cls.CHAT_START_EVENT, cls.SCHEDULED_START_EVENT} & names
            and not cls._converts_its_input(spec)
        )
        return cls(
            event_name=spec.event_name,
            event_parents=spec.event_parents,
            purpose=spec.event_schema.get("description") if fillable else None,
            input_schema=spec.api_input_schema if fillable else None,
        )

    @staticmethod
    def _converts_its_input(spec: EventSpecs) -> bool:
        """
        An input field shaped differently from the event's own field is one the API converts on the way in. Shape
        only: a title, description, default or example differing between the two models is no conversion.
        """
        sent = spec.api_input_schema.get("properties", {})
        kept = spec.event_schema.get("properties", {})
        shape = CallableStartEvent._shape
        return any(shape(kept.get(name)) != shape(field) for name, field in sent.items())

    @staticmethod
    def _shape(schema: Any, names_fields: bool = False) -> Any:
        """The schema without annotations; the keys of a `properties` map are field names, so all of them stay."""
        if isinstance(schema, dict):
            return {
                key: CallableStartEvent._shape(value, names_fields=key == "properties" and not names_fields)
                for key, value in schema.items()
                if names_fields or key not in _ANNOTATIONS
            }
        if isinstance(schema, list):
            return [CallableStartEvent._shape(item) for item in schema]
        return schema


class CallableAgent(BaseModel):
    """An online agent profile another agent may call, with what its model needs to decide whether to."""

    agent_class: Annotated[str, Field(description="Agent class name")]
    agent_id: Annotated[str, Field(description="Agent profile ID")]
    name: Annotated[LocaleString, Field(description="The profile's name")]
    description: Annotated[LocaleString, Field(description="The profile's description")]
    is_conversational: Annotated[bool, Field(description="Whether the agent starts from a chat message")]
    start_events: Annotated[
        list[CallableStartEvent],
        Field(description="The start events the agent accepts; empty on the wire, sent once per class instead"),
    ] = []


class ListCallableAgentsResponse(BaseModel):
    """Every online agent profile, and the start events of each class once; the asking agent narrows the profiles to
    what its user may use."""

    agents: Annotated[list[CallableAgent], Field(description="Online agent profiles")] = []
    start_events: Annotated[
        dict[str, list[CallableStartEvent]], Field(description="The start events of each online class, by class")
    ] = {}

    def with_start_events(self) -> list[CallableAgent]:
        """Every profile with its class's start events attached."""
        return [
            agent.model_copy(update={"start_events": self.start_events.get(agent.agent_class, [])})
            for agent in self.agents
        ]
