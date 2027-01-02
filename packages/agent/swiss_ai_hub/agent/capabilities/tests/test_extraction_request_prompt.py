"""Strict structured output requires every key of a location, so a model that wants to leave one out can only write
blanks until its output is cut. Only the prompt that asks again shows the shape: in the first one it changes how
requests without a folder are read."""

import pytest
from llama_index.core.prompts.rich import RichPromptTemplate

from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

_SHAPE = "{" + ", ".join(f'"{key}": …' for key in RequestedLocation.model_fields) + "}"


@pytest.mark.parametrize("locale", ["de", "en", "fr", "it"])
@pytest.mark.parametrize("answer_was_cut", [True, False])
def test_should_show_the_shape_of_a_location_only_when_an_answer_was_cut(answer_was_cut: bool, locale: str) -> None:
    template = RichPromptTemplate(AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request"))

    prompt = template.format(answer_was_cut=answer_was_cut)

    assert (_SHAPE in prompt) is answer_was_cut
