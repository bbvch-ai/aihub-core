import abc
import asyncio
import functools
import inspect
from collections.abc import Callable
from typing import ClassVar

from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.events.agent import ChatFeature, ToolDefinition
from swiss_ai_hub.core.events.agent.control.control_event import ControlEvent
from swiss_ai_hub.core.events.base_event import BaseEvent
from swiss_ai_hub.core.form.form import Form

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.context.run.run_context import RunContext


class Capability(abc.ABC):
    """
    A sub-workflow a blueprint calls by returning one of its request events and picks up again by consuming
    the matching result event, the way `HumanInTheLoop` and `AgentInTheLoop` work.

    A capability exposes typed helpers that build its request events (`Conversation.contextualize(...)`,
    `Memory.recall(...)`), and its steps are `@staticmethod`s decorated with `@step` that take the blueprint
    instance as their first parameter, so the dispatcher invokes them exactly as it invokes a method. Nothing is
    installed by listing: a blueprint whose steps return a capability's request event has that capability's
    steps composed into `get_steps()`, and the run's config is checked to carry `required_config`.
    """

    # The calls this capability answers: request event -> every outcome the call can end in. A call may answer
    # with one of several events, or end the run (a stop event outcome). Returning a request from a step is what
    # composes the capability's steps into the blueprint's workflow; the blueprint must consume every outcome that
    # is not a stop event, and validation checks the outcomes against what the capability's steps can emit.
    calls: ClassVar[dict[type[ControlEvent], tuple[type[ControlEvent], ...]]] = {}

    # The chat feature this capability serves, if any. A blueprint supports exactly the features of the
    # capabilities it installs, which is what chat clients use to decide which toggles to show.
    chat_feature: ClassVar[ChatFeature | None] = None
    # The config field that switches `chat_feature` off for a profile: a profile where it is unset shows no toggle
    # for the feature. None when every profile of a blueprint installing the capability offers it.
    chat_feature_config_field: ClassVar[str | None] = None

    # The tool the capability offers a blueprint's tool loop, if any. A model-chosen call then runs the capability's
    # own steps, with the same events as an explicit call: the capability's adapter steps turn a
    # `ToolCallApprovedEvent` for `tool_name` into its request and its answer into a `ToolResultEvent`.
    tool_name: ClassVar[str | None] = None
    tool_options: ClassVar[ToolOptions] = ToolOptions()
    # The form mixin a blueprint's config needs when it offers the tool, on top of `required_config`: settings that
    # only mean something for a model-chosen call, such as which collections the knowledge tool may search.
    tool_config: ClassVar[type[Form] | None] = None
    # Whether the capability offers a family of tools decided per run, named `{tool_name}__{member}`, instead of one.
    # `tool_name` then names the family wherever the profile refers to it: disabling it, or an approval rule. A member's
    # name must mean the same target in every run: approvals and declines are remembered under it.
    tool_family: ClassVar[bool] = False

    @classmethod
    def tool_definition(cls, context: ToolContext) -> ToolDefinition | None:
        """The tool as the model is offered it in this run; none when the profile and message give it nothing to do."""
        return None

    @classmethod
    async def tool_definitions(cls, context: ToolContext) -> list[ToolDefinition]:
        """Every tool the capability offers in this run: its one tool, or the members of its family."""
        definition = await asyncio.to_thread(cls.tool_definition, context)
        return [definition] if definition is not None else []

    @classmethod
    def owns_tool(cls, name: str | None) -> bool:
        if name is None or cls.tool_name is None:
            return False
        return name == cls.tool_name or (cls.tool_family and name.startswith(f"{cls.tool_name}__"))

    @classmethod
    async def member_options(cls, name: str, run_context: RunContext) -> ToolOptions:
        """How one member of the family presents itself and when its calls need approval, as offered in this run."""
        return cls.tool_options

    @classmethod
    def published_config[TConfig: AgentConfig](cls, config: TConfig, blueprint: type[Agent]) -> TConfig:
        """The config as discovery publishes it for a blueprint installing this capability; unchanged by default.

        For form elements only the blueprint can fill in, such as the options listing its own tools.
        """
        return config

    @classmethod
    def handles(cls) -> frozenset[type[ControlEvent]]:
        return frozenset(cls.calls)

    # The form mixin the capability's steps are annotated with; the blueprint's config must list it as a base.
    required_config: ClassVar[type[Form]] = Form

    @classmethod
    @functools.cache
    def own_steps(cls) -> list[Callable]:
        return [
            method
            for _, method in inspect.getmembers(cls, predicate=inspect.isfunction)
            if getattr(method, Agent.STEP_ANNOTATION, False)
        ]

    @classmethod
    def emittable_from(cls, request: type[ControlEvent]) -> set[type[BaseEvent]]:
        """Every event the capability's own steps can emit once the request arrives, following its internal chain."""
        produced: set[type[BaseEvent]] = {request}
        reached: list[Callable] = []
        changed = True
        while changed:
            changed = False
            for step in cls.own_steps():
                if step in reached or not produced & getattr(step, Agent.INPUT_EVENTS_ANNOTATION, set()):
                    continue
                reached.append(step)
                produced |= set(getattr(step, Agent.OUTPUT_EVENTS_ANNOTATION, set()))
                changed = True
        return produced - {request}

    @staticmethod
    def produced_events(steps: list[Callable]) -> set[type[BaseEvent]]:
        return {event for step in steps for event in getattr(step, Agent.OUTPUT_EVENTS_ANNOTATION, set())}
