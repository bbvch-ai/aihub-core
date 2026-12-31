from swiss_ai_hub.core.auth import UserIdentity

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approvals import ToolApprovals
from swiss_ai_hub.agent.capabilities.tool_loop.tool_availability import ToolAvailability
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.capabilities.tool_loop.tool_set import ToolSet
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext

REMEMBERING_POLICIES = frozenset({ToolApprovalPolicy.ONCE_PER_RUN, ToolApprovalPolicy.ONCE_PER_THREAD})


class ToolApprovalCoverage:
    """The other tools a remembered approval lets through, as the approved tool's `approval_covers` names them.

    One source for both what the prompt names and what is remembered, so the user is told exactly what an approval
    carries. Only tools that may run here and whose own policy lets an approval last as long as this one count: a tool
    asked more often than the approval lasts, or never, is neither named nor remembered. Naming a tool asked once per
    answer under an approval for the conversation would promise what the next answer does not keep.
    """

    @staticmethod
    async def covered(
        agent_type: type[Agent],
        tool_set: ToolSet,
        name: str,
        options: ToolOptions,
        config: ToolLoopConfig,
        run_context: RunContext,
    ) -> list[tuple[str, ToolOptions]]:
        scope = ToolApprovals.policy(name, options, config, tool_set.family_of(name))
        if scope not in REMEMBERING_POLICIES:
            return []
        covered = []
        for other in dict.fromkeys(options.approval_covers):
            if other == name or not await ToolAvailability.allows(other, tool_set, config, run_context, agent_type):
                continue
            other_options = await tool_set.options_in_run(other, run_context)
            policy = ToolApprovals.policy(other, other_options, config, tool_set.family_of(other))
            if policy in REMEMBERING_POLICIES and policy.stricter(scope) == scope:
                covered.append((other, other_options))
        return covered

    @staticmethod
    async def remember(
        agent_type: type[Agent],
        tool_set: ToolSet,
        name: str,
        options: ToolOptions,
        config: ToolLoopConfig,
        run_context: RunContext,
        thread_context: ThreadContext,
        user: UserIdentity | None,
    ) -> None:
        """Remember the covered tools for as long as the approval itself: a command allowed for the answer lets a file
        change through for the answer, even where file changes alone are allowed for the conversation."""
        scope = ToolApprovals.policy(name, options, config, tool_set.family_of(name))
        for other, other_options in await ToolApprovalCoverage.covered(
            agent_type, tool_set, name, options, config, run_context
        ):
            await ToolApprovals.remember(
                other,
                other_options,
                config,
                run_context,
                thread_context,
                user,
                tool_set.family_of(other),
                within=scope,
            )
