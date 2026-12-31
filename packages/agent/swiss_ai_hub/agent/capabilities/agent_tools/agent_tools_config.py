from typing import Annotated, ClassVar, Self

from pydantic import Field
from swiss_ai_hub.core.agents import AgentRef
from swiss_ai_hub.core.form import Checkbox, InputNumber, Select
from swiss_ai_hub.core.form.constraints import Ge, Le
from swiss_ai_hub.core.form.form import Form

from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_choice import AgentToolChoice
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_rule import ToolApprovalRule
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

MIN_TIMEOUT_SECONDS, MAX_TIMEOUT_SECONDS = 10, 900
MIN_MAX_WAIT_MINUTES, MAX_MAX_WAIT_MINUTES = 1, 240


class AgentToolsConfig(Form):
    """Which agents a profile's model may call as tools, and how long it waits for one."""

    max_depth: ClassVar[int] = 2
    """How long a chain of agents calling agents may grow; an agent at the limit is offered none. The deployment's,
    not a profile's: every profile in a chain checks only its own limit, so one raised limit would lift them all."""

    only_listed: Annotated[
        bool | Checkbox,
        Field(description="Offer only the agents listed below; otherwise every agent the asking user may use."),
    ] = False
    agents: Annotated[
        list[AgentToolChoice],
        Field(
            description="Agents with an approval policy of their own, and with `only_listed` the only ones offered.",
            title="Agents to Ask",
        ),
    ] = []
    default_approval: Annotated[
        ToolApprovalPolicy | Select,
        Field(description="When a call to an agent not listed needs the user's approval."),
    ] = ToolApprovalPolicy.NEVER
    timeout_seconds: Annotated[
        int | InputNumber,
        Field(
            description="How long the model waits for an agent that shows no progress before it is told the agent did "
            "not answer."
        ),
        Ge(MIN_TIMEOUT_SECONDS),
        Le(MAX_TIMEOUT_SECONDS),
    ] = 180
    max_wait_minutes: Annotated[
        int | InputNumber,
        Field(description="How long the model waits for an agent in total, however much progress it shows."),
        Ge(MIN_MAX_WAIT_MINUTES),
        Le(MAX_MAX_WAIT_MINUTES),
    ] = 10

    @classmethod
    def as_form(cls) -> Self:
        return cls(
            only_listed=Checkbox(
                label=AgentLocaleString.from_i18n_path("agent.agent_tools.config.only_listed.label"),
                help=AgentLocaleString.from_i18n_path("agent.agent_tools.config.only_listed.help"),
            ),
            agents=[AgentToolChoice.as_form()],
            default_approval=ToolApprovalRule.policy_input(
                AgentLocaleString.from_i18n_path("agent.agent_tools.config.default_approval.label"),
                AgentLocaleString.from_i18n_path("agent.agent_tools.config.default_approval.help"),
            ),
            timeout_seconds=InputNumber(
                label=AgentLocaleString.from_i18n_path("agent.agent_tools.config.timeout_seconds.label"),
                help=AgentLocaleString.from_i18n_path("agent.agent_tools.config.timeout_seconds.help"),
                min=MIN_TIMEOUT_SECONDS,
                max=MAX_TIMEOUT_SECONDS,
                step=10,
            ),
            max_wait_minutes=InputNumber(
                label=AgentLocaleString.from_i18n_path("agent.agent_tools.config.max_wait_minutes.label"),
                help=AgentLocaleString.from_i18n_path("agent.agent_tools.config.max_wait_minutes.help"),
                min=MIN_MAX_WAIT_MINUTES,
                max=MAX_MAX_WAIT_MINUTES,
            ),
        )

    @property
    def max_timeout_seconds(self) -> int:
        """Never below `timeout_seconds`, so a profile saved with a long wait keeps it whole."""
        return max(self.max_wait_minutes * 60, self.timeout_seconds)

    def choice_for(self, agent_class: str, agent_id: str) -> AgentToolChoice | None:
        return next(
            (choice for choice in self.agents if choice.agent == AgentRef(agent_class=agent_class, agent_id=agent_id)),
            None,
        )

    def admits(self, agent_class: str, agent_id: str) -> bool:
        return not self.only_listed or self.choice_for(agent_class, agent_id) is not None

    def approval_for(self, agent_class: str, agent_id: str) -> ToolApprovalPolicy:
        choice = self.choice_for(agent_class, agent_id)
        return ToolApprovalPolicy(choice.approval if choice else self.default_approval)
