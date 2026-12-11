"""The startup migration that strips the retired `cronInput` element from class forms stored before #2655.

Without it the API stops at its first read of stored forms, because `form_elements` validates against the element
types that exist and `cronInput` is no longer one.
"""

import pytest
from swiss_ai_hub.core.persistence.agents import AgentClassEntity

from swiss_ai_hub.api.runners.lifetime.retired_cron_element_migration import RetiredCronElementMigration

pytestmark = pytest.mark.beanie

_TEXT = {"formkit": "primeInputText", "name": "system_prompt", "label": {"en": "Prompt"}}
_CRON = {"formkit": "cronInput", "name": "cron", "label": {"en": "Schedule"}}


async def _agent_class(agent_class: str, form: list[dict]) -> None:
    await AgentClassEntity(
        agent_class=agent_class,
        form=form,
        is_conversational=False,
        is_schedulable=True,
        start_events=[],
        stop_events=[],
        network_graph={},
    ).insert()


async def test_removes_the_element_and_keeps_the_rest_of_the_form():
    await _agent_class("CronDemoAgent", [_TEXT, _CRON])

    assert await RetiredCronElementMigration.run() == 1

    stored = await AgentClassEntity.get_by_agent_class("CronDemoAgent")
    assert [element.name for element in stored.form_elements] == ["system_prompt"]


async def test_a_form_stored_before_cannot_be_read_without_it():
    """Pins why the migration exists, and why it runs before the first read of stored forms."""
    await _agent_class("CronDemoAgent", [_TEXT, _CRON])

    with pytest.raises(ValueError):
        _ = (await AgentClassEntity.get_by_agent_class("CronDemoAgent")).form_elements


async def test_leaves_other_classes_alone_and_is_a_no_op_on_the_next_start():
    await _agent_class("ChatAgent", [_TEXT])
    await _agent_class("CronDemoAgent", [_TEXT, _CRON])

    assert await RetiredCronElementMigration.run() == 1
    assert await RetiredCronElementMigration.run() == 0
    assert [e.name for e in (await AgentClassEntity.get_by_agent_class("ChatAgent")).form_elements] == ["system_prompt"]
