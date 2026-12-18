import pytest

from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument

pytestmark = pytest.mark.beanie


async def _store(agent_class: str, agent_id: str, name: LocaleString) -> None:
    await AgentConfigEntityDocument(
        agent_class=agent_class,
        agent_id=agent_id,
        name=name,
        description=LocaleString(en="A profile"),
        icon="meteor-icons:robot",
        config_data={"llm": {"temperature": 0.2}},
    ).insert()


async def _found_ids(agent_classes: list[str], name: str | None = None) -> set[str]:
    return {summary.agent_id for summary in await AgentConfigEntityDocument.find_summaries(agent_classes, name)}


async def test_summary_carries_the_card_fields_in_every_locale() -> None:
    await _store("RAGAgent", "hr", LocaleString(en="HR", de="Personal"))

    [summary] = await AgentConfigEntityDocument.find_summaries(["RAGAgent"])

    assert (summary.agent_class, summary.agent_id, summary.icon) == ("RAGAgent", "hr", "meteor-icons:robot")
    assert (summary.name.en, summary.name.de, summary.description.en) == ("HR", "Personal", "A profile")


async def test_only_the_requested_classes_are_returned() -> None:
    await _store("RAGAgent", "hr", LocaleString(en="HR"))
    await _store("ChatAgent", "chat", LocaleString(en="Chat"))
    await _store("RetiredAgent", "old", LocaleString(en="Old"))

    assert await _found_ids(["RAGAgent", "ChatAgent"]) == {"hr", "chat"}
    assert await _found_ids([]) == set()


async def test_name_filter_matches_any_locale_and_takes_the_text_literally() -> None:
    await _store("RAGAgent", "hr", LocaleString(en="HR", de="Personal (intern)"))
    await _store("RAGAgent", "it", LocaleString(en="IT"))

    assert await _found_ids(["RAGAgent"], "personal (") == {"hr"}
    assert await _found_ids(["RAGAgent"], ".*") == set()
