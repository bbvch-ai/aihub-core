from swiss_ai_hub.core.auth import UserIdentity

from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext


class ToolApprovals:
    """Which calls need the user's approval, and which approvals the user already gave for the run or conversation."""

    _DELEGATED_BY_KEY = "delegated_by"

    @staticmethod
    async def nobody_to_ask(run_context: RunContext) -> bool:
        """
        Whether a model in another run called this one as a tool. Such a run has a thread of its own that no one
        sees, so an approval it asked for would never come; the dispatcher fails a run that asks.
        """
        delegation = await run_context.get(ToolApprovals._DELEGATED_BY_KEY)
        return bool(delegation and delegation.get("tool_call_id"))

    @staticmethod
    def ever_asks(name: str, options: ToolOptions, config: ToolLoopConfig, family: str | None = None) -> bool:
        """Whether a call can need an approval in a fresh run, where no approval has carried over yet."""
        return ToolApprovals.policy(name, options, config, family) != ToolApprovalPolicy.NEVER

    @staticmethod
    def policy(
        name: str, options: ToolOptions, config: ToolLoopConfig, family: str | None = None
    ) -> ToolApprovalPolicy:
        """
        The profile's rule for the tool, else the tool's default; a tool approved per call never lets an approval
        carry over. A rule on a whole family meets a member's own default, set where the member is configured, and
        the stricter of the two applies: neither place can quietly undo what the other asks for.
        """
        rule = config.approval_rule_for(name)
        family_rule = config.approval_rule_for(family) if family and not rule else None
        if rule:
            policy = ToolApprovalPolicy(rule.policy)
        elif family_rule:
            policy = ToolApprovalPolicy(family_rule.policy).stricter(options.default_approval)
        else:
            policy = ToolApprovalPolicy(options.default_approval)
        if options.approve_every_call and policy in {
            ToolApprovalPolicy.ONCE_PER_RUN,
            ToolApprovalPolicy.ONCE_PER_THREAD,
        }:
            return ToolApprovalPolicy.EVERY_CALL
        return policy

    @staticmethod
    async def needs_approval(
        name: str,
        options: ToolOptions,
        config: ToolLoopConfig,
        run_context: RunContext,
        thread_context: ThreadContext,
        user: UserIdentity | None,
        family: str | None = None,
    ) -> bool:
        """A tool asked once per conversation also runs on an approval kept for this run alone, which is how a
        command allowed for the answer lets the tools it covers through for that answer."""
        match ToolApprovals.policy(name, options, config, family):
            case ToolApprovalPolicy.NEVER:
                return False
            case ToolApprovalPolicy.ONCE_PER_RUN:
                return not await run_context.get(ToolApprovals._key(name), False)
            case ToolApprovalPolicy.ONCE_PER_THREAD:
                return not (
                    await run_context.get(ToolApprovals._key(name), False)
                    or await thread_context.get(ToolApprovals._thread_key(name, user), False)
                )
        return True

    @staticmethod
    async def remember(
        name: str,
        options: ToolOptions,
        config: ToolLoopConfig,
        run_context: RunContext,
        thread_context: ThreadContext,
        user: UserIdentity | None,
        family: str | None = None,
        within: ToolApprovalPolicy | None = None,
    ) -> None:
        """Remember an approval as the tool's policy allows; `within` narrows it to the scope of the approval that
        covers it, so a tool approved through another is never let through for longer than that one."""
        policy = ToolApprovals.policy(name, options, config, family)
        match policy.stricter(within) if within else policy:
            case ToolApprovalPolicy.ONCE_PER_RUN:
                await run_context.set(ToolApprovals._key(name), True)
            case ToolApprovalPolicy.ONCE_PER_THREAD:
                await thread_context.set(ToolApprovals._thread_key(name, user), True)

    @staticmethod
    def remembered_approver(
        name: str, options: ToolOptions, config: ToolLoopConfig, user: UserIdentity | None, family: str | None = None
    ) -> str | None:
        """Who approved a call that runs without asking: the run's user when an approval of theirs carried over, since
        approvals are remembered per run and per user; nobody for a tool that never asks."""
        if user is None or ToolApprovals.policy(name, options, config, family) == ToolApprovalPolicy.NEVER:
            return None
        return user.id

    @staticmethod
    def _key(tool_name: str) -> str:
        return f"tool_loop:approved:{tool_name}"

    @staticmethod
    def _thread_key(tool_name: str, user: UserIdentity | None) -> str:
        """Per user, since one member's approval must not run tools in another member's runs of a shared thread."""
        key = ToolApprovals._key(tool_name)
        return f"{key}:{user.id}" if user else key
