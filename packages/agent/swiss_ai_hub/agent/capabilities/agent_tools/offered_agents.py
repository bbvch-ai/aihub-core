import re
from typing import Annotated

from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events import EventSpecs
from swiss_ai_hub.core.rpc import CallableAgent
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_offer import AgentToolOffer
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tools_config import AgentToolsConfig
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agent import OfferedAgent
from swiss_ai_hub.agent.context.run.run_context import RunContext

TOOL_NAME_LIMIT = 64
CHAT_START_EVENT = "UserMessageEvent"
SCHEDULED_START_EVENT = "CronStartEvent"


class OfferedAgents:
    """
    The agents a run offers its model, chosen once per run and kept in the run context.

    A call is resolved against this record only, never against the name the model wrote, so the model cannot reach
    an agent it was not offered: one the user may not use, the asking agent itself, or one the profile leaves out.
    A conversational agent is one tool taking a message; every other start event an agent accepts is a tool of its
    own taking that event's inputs.
    """

    _KEY = "agent_tools:offered"

    @staticmethod
    def choose(
        online: Annotated[list[CallableAgent], "Every online agent profile"],
        config: AgentToolsConfig,
        access: AccessChecker,
        caller: Annotated[AgentInstanceTopic | None, "The asking run, never offered to itself"],
        family: Annotated[str, "The tool family's name, the prefix of every tool"],
    ) -> list[AgentToolOffer]:
        chosen: list[AgentToolOffer] = []
        taken: set[str] = set()
        for agent in sorted(online, key=lambda candidate: (candidate.agent_class, candidate.agent_id)):
            if not OfferedAgents._may_offer(agent, config, access, caller):
                continue
            approval = config.approval_for(agent.agent_class, agent.agent_id)
            if agent.is_conversational:
                tool_name = OfferedAgents._tool_name(f"{family}__{agent.agent_id}", taken)
                offered = OfferedAgent(
                    tool_name=tool_name,
                    agent_class=agent.agent_class,
                    agent_id=agent.agent_id,
                    name=agent.name,
                    approval=approval,
                )
                chosen.append(AgentToolOffer(offered=offered, description=agent.description, purpose=None))
            for spec in OfferedAgents.typed_start_events(agent):
                stem = f"{family}__{agent.agent_id}__{OfferedAgents._slug(spec.event_name)}"
                tool_name = OfferedAgents._tool_name(stem, taken)
                offered = OfferedAgent(
                    tool_name=tool_name,
                    agent_class=agent.agent_class,
                    agent_id=agent.agent_id,
                    name=agent.name,
                    approval=approval,
                    event_name=spec.event_name,
                    event_parents=spec.event_parents,
                    input_schema=spec.api_input_schema,
                )
                purpose = spec.event_schema.get("description")
                chosen.append(AgentToolOffer(offered=offered, description=agent.description, purpose=purpose))
        return chosen

    @staticmethod
    def typed_start_events(agent: CallableAgent) -> list[EventSpecs]:
        """The start events a model can fill in itself: not a chat message (that is the message tool), not a
        schedule (it takes no inputs), and none whose API input the event converts itself, such as files sent
        inline, which a model cannot produce."""
        return [
            spec
            for spec in agent.start_events
            if spec.api_input_schema is not None
            and not {CHAT_START_EVENT, SCHEDULED_START_EVENT} & {spec.event_name, *spec.event_parents}
            and not OfferedAgents._converts_its_input(spec)
        ]

    @staticmethod
    async def keep(offered: list[OfferedAgent], run_context: RunContext) -> None:
        await run_context.set(OfferedAgents._KEY, {agent.tool_name: agent.model_dump(mode="json") for agent in offered})

    @staticmethod
    async def find(tool_name: str, run_context: RunContext) -> OfferedAgent | None:
        offered = (await run_context.get(OfferedAgents._KEY, {})).get(tool_name)
        return OfferedAgent.model_validate(offered) if offered else None

    @staticmethod
    def _may_offer(
        agent: CallableAgent, config: AgentToolsConfig, access: AccessChecker, caller: AgentInstanceTopic | None
    ) -> bool:
        if not config.admits(agent.agent_class, agent.agent_id):
            return False
        if caller and (agent.agent_class, agent.agent_id) == (caller.agent_class, caller.agent_id):
            return False
        return access.has_access_to_agent(agent.agent_class, agent.agent_id)

    @staticmethod
    def _converts_its_input(spec: EventSpecs) -> bool:
        """An input field shaped differently from the event's own field is one the API converts on the way in."""
        sent = spec.api_input_schema.get("properties", {})
        kept = spec.event_schema.get("properties", {})
        return any(kept.get(name) != field for name, field in sent.items())

    @staticmethod
    def _tool_name(stem: str, taken: set[str]) -> str:
        """The stem within the 64 characters a tool name may have; a suffix tells clashing names apart."""
        stem = re.sub(r"[^a-zA-Z0-9_-]", "_", stem)[:TOOL_NAME_LIMIT]
        name, counter = stem, 2
        while name in taken:
            suffix = f"_{counter}"
            name, counter = stem[: TOOL_NAME_LIMIT - len(suffix)] + suffix, counter + 1
        taken.add(name)
        return name

    @staticmethod
    def _slug(event_name: str) -> str:
        return re.sub(r"(?<!^)(?=[A-Z])", "_", event_name.removesuffix("Event")).lower()
