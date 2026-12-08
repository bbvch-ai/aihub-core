from typing import Annotated, ClassVar, Self

from pydantic import Field
from swiss_ai_hub.core.agents import AgentRef
from swiss_ai_hub.core.form import AgentSelector, Select
from swiss_ai_hub.core.form.form import Form
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_rule import ToolApprovalRule
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString


class AgentToolChoice(Form):
    """One agent a profile names for its model to call, and when such a call needs the user's approval."""

    repeater_help: ClassVar[LocaleString | None] = AgentLocaleString.from_i18n_path(
        "agent.agent_tools.config.agents_help"
    )

    agent: Annotated[AgentRef | AgentSelector, Field(description="The agent profile the model may call.")]
    approval: Annotated[
        ToolApprovalPolicy | Select, Field(description="When a call to this agent needs the user's approval.")
    ] = ToolApprovalPolicy.NEVER

    @classmethod
    def as_form(cls) -> Self:
        return cls(
            agent=AgentSelector(
                label=AgentLocaleString.from_i18n_path("agent.agent_tools.config.agent.label"),
                help=AgentLocaleString.from_i18n_path("agent.agent_tools.config.agent.help"),
            ),
            approval=ToolApprovalRule.policy_input(
                AgentLocaleString.from_i18n_path("agent.agent_tools.config.approval.label"),
                AgentLocaleString.from_i18n_path("agent.agent_tools.config.approval.help"),
            ),
        )
