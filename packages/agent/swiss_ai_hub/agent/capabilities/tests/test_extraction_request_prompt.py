"""The prompt that reads a table request shows each nested object with all its keys. Strict structured output requires
every key, so a model that wants to leave one out can only write blanks until its output is cut."""

import json
import re

import pytest
from pydantic import BaseModel
from swiss_ai_hub.core.generative_ai import DocumentAttributeCondition

from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

_JSON_OBJECT = re.compile(r'\{"[^{}]*\}')


@pytest.mark.parametrize("locale", ["de", "en", "fr", "it"])
@pytest.mark.parametrize("nested", [RequestedLocation, DocumentAttributeCondition])
def test_should_show_every_key_when_an_answer_holds_nested_objects(nested: type[BaseModel], locale: str) -> None:
    prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")

    examples = [json.loads(example) for example in _JSON_OBJECT.findall(prompt)]

    assert list(nested.model_fields) in [list(example) for example in examples]
