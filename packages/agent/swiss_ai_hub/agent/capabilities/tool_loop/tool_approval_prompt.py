from swiss_ai_hub.core.events.agent import (
    ToolApprovalChoice,
    ToolApprovalRequestEvent,
    ToolApprovalResponseEvent,
    ToolEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.topic_managers import AgentTopicManager
from swiss_ai_hub.core.topics import PartialAgentTopic

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_coverage import ToolApprovalCoverage
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approvals import ToolApprovals
from swiss_ai_hub.agent.capabilities.tool_loop.tool_call_purpose import ToolCallPurpose
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.capabilities.tool_loop.tool_set import ToolSet
from swiss_ai_hub.agent.context.run.run_context import RunContext

SCOPES = {ToolApprovalPolicy.ONCE_PER_RUN: "run", ToolApprovalPolicy.ONCE_PER_THREAD: "thread"}


class ToolApprovalPrompt:
    """The question a tool call puts to the user, and the ways they may answer it.

    The call is shown as it will run; the model's own description of it only beside it, labelled. When the tool's
    policy lets an approval carry over, the user picks whether it does, and the choice names every other tool it
    lets through as well.
    """

    @staticmethod
    async def request(
        agent_type: type[Agent],
        call: ToolEvent,
        tool_set: ToolSet,
        options: ToolOptions,
        config: ToolLoopConfig,
        run_context: RunContext,
        t: LocaleHandler,
        family: str,
        cite_sources: bool,
    ) -> ToolApprovalRequestEvent:
        name = call.name or ""
        arguments = call.parameters or {}
        summary = options.summary_in(arguments, t.locale)
        return ToolApprovalRequestEvent(
            question=t(
                "agent.tool_loop.approval.question" if summary else "agent.tool_loop.approval.question_plain",
                tool=options.label_in(name, t.locale),
                summary=summary,
            ),
            topic=PartialAgentTopic(
                event_type=AgentTopicManager.CONTROL_EVENT,
                event_name=ToolApprovalResponseEvent.event_name_from_class(),
            ),
            tool_call_id=call.tool_call_id,
            name=name,
            arguments=arguments,
            kind=tool_set.kind(name),
            cite_sources=cite_sources,
            purpose=ToolCallPurpose.for_prompt(arguments, options, t),
            choices=await ToolApprovalPrompt._choices(
                agent_type, tool_set, name, options, config, run_context, t, family
            ),
        )

    @staticmethod
    async def _choices(
        agent_type: type[Agent],
        tool_set: ToolSet,
        name: str,
        options: ToolOptions,
        config: ToolLoopConfig,
        run_context: RunContext,
        t: LocaleHandler,
        family: str,
    ) -> list[ToolApprovalChoice]:
        """None for a tool asked on every call, which stays a plain yes/no: there is nothing to carry over."""
        scope = SCOPES.get(ToolApprovals.policy(name, options, config, family))
        if scope is None:
            return []
        covered = await ToolApprovalCoverage.covered(agent_type, tool_set, name, options, config, run_context)
        tools = ", ".join(other_options.label_in(other, t.locale) for other, other_options in covered)
        remembering = (
            t(f"agent.tool_loop.approval.choices.{scope}_covering", tools=tools)
            if tools
            else t(f"agent.tool_loop.approval.choices.{scope}")
        )
        return [
            ToolApprovalChoice(label=t("agent.tool_loop.approval.choices.once"), remember=False),
            ToolApprovalChoice(label=remembering, remember=True),
        ]
