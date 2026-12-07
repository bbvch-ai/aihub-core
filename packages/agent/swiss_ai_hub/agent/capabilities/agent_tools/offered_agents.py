import hashlib
import logging
import re
from typing import Annotated

from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.rpc import CallableAgent, CallableStartEvent
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_offer import AgentToolOffer
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tools_config import AgentToolsConfig
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agent import OfferedAgent
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.context.run.run_context import RunContext

logger = logging.getLogger(__name__)

TOOL_NAME_LIMIT = 64
TARGET_HASH_LENGTH = 8
MAX_OFFERED_TOOLS = 40


class OfferedAgents:
    """
    The agents a run offers its model, chosen once per run and kept in the run context.

    A call is resolved against this record only, never against the name the model wrote, so the model cannot reach
    an agent it was not offered: one the user may not use, the asking agent itself, or one the profile leaves out.
    A conversational agent is one tool taking a message; every other start event an agent accepts is a tool of its
    own taking that event's inputs. At most `MAX_OFFERED_TOOLS` are offered, the profile's listed agents first: every
    tool's schema is part of each prompt, and providers refuse more than 128 tools in one request.

    A tool's name always means the same target (`_tool_name`): approvals, declines and approval rules are kept under
    the name, so a name that passed to another agent would carry them over to it.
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
        listed_first = sorted(
            online,
            key=lambda candidate: (
                config.choice_for(candidate.agent_class, candidate.agent_id) is None,
                candidate.agent_class,
                candidate.agent_id,
            ),
        )
        for agent in listed_first:
            if OfferedAgents._may_offer(agent, config, access, caller):
                chosen.extend(OfferedAgents._offers_of(agent, config, family))
        if len(chosen) > MAX_OFFERED_TOOLS:
            logger.warning(
                "[agent-tools] %s agent tools available, offering the first %s; list the agents on the profile to "
                "choose which",
                len(chosen),
                MAX_OFFERED_TOOLS,
            )
        offered = chosen[:MAX_OFFERED_TOOLS]
        OfferedAgents._check_distinct(offered)
        return offered

    @staticmethod
    def _offers_of(agent: CallableAgent, config: AgentToolsConfig, family: str) -> list[AgentToolOffer]:
        """
        A conversational agent's message tool, then one tool per start event a model can fill in. A typed start event
        of an agent the profile does not list asks the user on every call: such events tend to act on things (move
        mail, file a draft), and the asking model reads untrusted pages and files that could steer it into them.
        """
        approval = config.approval_for(agent.agent_class, agent.agent_id)
        listed = config.choice_for(agent.agent_class, agent.agent_id) is not None
        typed_approval = approval if listed else ToolApprovalPolicy.EVERY_CALL
        offers: list[AgentToolOffer] = []
        common = {
            "agent_class": agent.agent_class,
            "agent_id": agent.agent_id,
            "name": agent.name,
            "approval": approval,
        }
        if agent.is_conversational:
            offered = OfferedAgent(tool_name=OfferedAgents._tool_name(family, agent), **common)
            offers.append(AgentToolOffer(offered=offered, description=agent.description, purpose=None))
        for spec in OfferedAgents.typed_start_events(agent):
            offered = OfferedAgent(
                tool_name=OfferedAgents._tool_name(family, agent, spec.event_name),
                event_name=spec.event_name,
                event_parents=spec.event_parents,
                input_schema=spec.input_schema,
                **(common | {"approval": typed_approval}),
            )
            offers.append(AgentToolOffer(offered=offered, description=agent.description, purpose=spec.purpose))
        return offers

    @staticmethod
    def typed_start_events(agent: CallableAgent) -> list[CallableStartEvent]:
        """The start events a model can fill in itself, as the API announced them (`CallableStartEvent.from_specs`)."""
        return [spec for spec in agent.start_events if spec.is_fillable]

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
    def _tool_name(family: str, agent: CallableAgent, event_name: str | None = None) -> str:
        """
        The same name for the same target in every run, whatever else is offered: a readable part cut to leave room
        within the 64 characters a tool name may have, and a hash of the target that tells apart agents sharing an id.
        """
        readable = f"{family}__{agent.agent_id}" + (f"__{OfferedAgents._slug(event_name)}" if event_name else "")
        readable = re.sub(r"[^a-zA-Z0-9_-]", "_", readable)[: TOOL_NAME_LIMIT - TARGET_HASH_LENGTH - 1]
        target = "\0".join((agent.agent_class, agent.agent_id, event_name or ""))
        return f"{readable}_{OfferedAgents._hash(target)}"

    @staticmethod
    def _hash(target: str) -> str:
        return hashlib.sha256(target.encode()).hexdigest()[:TARGET_HASH_LENGTH]

    @staticmethod
    def _check_distinct(offers: list[AgentToolOffer]) -> None:
        """Two targets under one name would share each other's approvals, so a hash collision stops the run."""
        by_name: dict[str, OfferedAgent] = {}
        for offer in offers:
            other = by_name.setdefault(offer.offered.tool_name, offer.offered)
            if other is not offer.offered:
                raise ValueError(
                    f"Agent tools {other.agent_class}/{other.agent_id} {other.event_name or ''} and "
                    f"{offer.offered.agent_class}/{offer.offered.agent_id} {offer.offered.event_name or ''} share the "
                    f"tool name {offer.offered.tool_name}"
                )

    @staticmethod
    def _slug(event_name: str) -> str:
        return re.sub(r"(?<!^)(?=[A-Z])", "_", event_name.removesuffix("Event")).lower()
