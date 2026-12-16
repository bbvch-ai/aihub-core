"""Discovery reports which agents can be fired on a schedule, and offers no schedule on any profile form.

Schedules are records of their own since #2655, aimed at a profile of a schedulable class. So `AgentRunner`
still derives `is_schedulable` from the start events, but neither published surface (the rendered form and the
submission JSON schema) carries a schedule any more, for schedulable agents or others.
"""

from typing import Annotated, ClassVar

from pydantic import Field
from swiss_ai_hub.core.agents import ANONYMISE_CONFIG_KEY, AgentConfig
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import CronStartEvent, StopEvent, UserMessageEvent
from swiss_ai_hub.core.form import ConfigSpecs
from swiss_ai_hub.core.form.elements.input_text import InputText
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.runners.agent_runner import AgentRunner
from swiss_ai_hub.agent.workflow.decorators.step import step

_RETIRED_PROFILE_SCHEDULE_KEY = "cron"


class _CronAgent(Agent):
    name: ClassVar[LocaleString] = LocaleString(en="Cron Agent")
    description: ClassVar[LocaleString] = LocaleString(en="Runs on a schedule")
    icon: ClassVar[str] = "mage:clock"

    @step()
    async def run(self, event: CronStartEvent, displayer: EventDisplayer) -> StopEvent:
        return StopEvent()


class _ChatAgent(Agent):
    name: ClassVar[LocaleString] = LocaleString(en="Chat Agent")
    description: ClassVar[LocaleString] = LocaleString(en="Answers messages")
    icon: ClassVar[str] = "mage:robot"

    @step()
    async def run(self, event: UserMessageEvent, displayer: EventDisplayer) -> StopEvent:
        return StopEvent()


class _SettingsConfig(AgentConfig):
    """A blueprint with a setting of its own, so field ordering is observable."""

    system_prompt: Annotated[str | InputText, Field(description="Prompt")] = "hi"

    @classmethod
    def as_form(cls) -> "_SettingsConfig":
        base = AgentConfig.as_form()
        return cls(
            agent_id=base.agent_id,
            name=base.name,
            description=base.description,
            icon=base.icon,
            system_prompt=InputText(label=LocaleString(en="Prompt")),
        )


def _runner(agent_type: type[Agent]) -> AgentRunner:
    return AgentRunner(agent_type=agent_type, agent_config=AgentConfig.as_form())


def _schema_properties(runner: AgentRunner) -> set[str]:
    specs = ConfigSpecs.from_form(runner.published_config, runner.agent_class)
    return set(specs.config_schema["properties"])


class TestSchedulabilityIsDerived:
    def test_handling_the_cron_start_event_is_the_whole_opt_in(self) -> None:
        assert _runner(_CronAgent).is_schedulable is True

    def test_an_agent_that_does_not_handle_it_is_not_schedulable(self) -> None:
        assert _runner(_ChatAgent).is_schedulable is False


class TestNoProfileFormOffersASchedule:
    def test_a_schedulable_agent_publishes_no_schedule_element(self) -> None:
        assert _RETIRED_PROFILE_SCHEDULE_KEY not in [element.name for element in _runner(_CronAgent).form]

    def test_a_schedulable_agent_publishes_no_schedule_in_its_schema(self) -> None:
        assert _RETIRED_PROFILE_SCHEDULE_KEY not in _schema_properties(_runner(_CronAgent))

    def test_another_agent_publishes_none_either(self) -> None:
        assert _RETIRED_PROFILE_SCHEDULE_KEY not in [element.name for element in _runner(_ChatAgent).form]


class TestThePlatformToggleRendersAfterTheBlueprintsOwnSettings:
    def test_the_blueprints_own_order_is_preserved_with_anonymise_last(self) -> None:
        """`anonymise` is declared on the base and Pydantic orders base fields first, so left in place it
        lands between the identity fields and a blueprint's first real setting."""
        runner = AgentRunner(agent_type=_CronAgent, agent_config=_SettingsConfig.as_form())

        assert [element.name for element in runner.form] == [
            "agent_id",
            "name",
            "description",
            "icon",
            "system_prompt",
            ANONYMISE_CONFIG_KEY,
        ]
