"""The Knowledge Extraction Agent's profile sets the columns its tables always hold (#573 follow-up): its form offers
them, a chat request adds columns after them, and the request as understood names them apart."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.events.agent import RecordsExtractedEvent
from swiss_ai_hub.core.form import InputText

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form import ExtractionRequestForm
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent import KnowledgeExtractionAgent
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent_config import (
    KnowledgeExtractionAgentConfig,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.tests.test_selection_from_the_prompt import (
    DOCUMENTS,
    _config,
    _reading,
    _Run,
    _Thread,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_config import RecordExtractionConfig
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
COLUMNS = "invoice number, date, supplier, total"
SCOPE_OF = "swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent.KnowledgeDocumentScope.of"


def _with_columns(columns: str) -> KnowledgeExtractionAgentConfig:
    config = _config()
    return config.model_copy(
        update={"record_extraction": RecordExtractionConfig(confirm_request=False, columns=columns)}
    )


def test_the_profile_form_offers_the_columns_ahead_of_the_other_extraction_settings():
    extraction = KnowledgeExtractionAgentConfig.as_form().record_extraction

    assert isinstance(extraction.columns, InputText)
    assert next(iter(RecordExtractionConfig.model_fields)) == "columns"
    assert _config().record_extraction.columns == ""
    assert extraction.columns.required is False


@pytest.mark.asyncio
async def test_a_chat_request_adds_its_columns_after_the_profiles():
    reading = _reading().model_copy(update={"fields": "due date"})

    request, _, _ = await _Run(_with_columns(COLUMNS), DOCUMENTS).ask("invoices from Hooli, with the due date", reading)

    assert request.fields == f"{COLUMNS}, due date"


@pytest.mark.asyncio
async def test_a_chat_request_naming_no_column_gets_the_profiles():
    reading = _reading().model_copy(update={"fields": ""})

    request, _, _ = await _Run(_with_columns(COLUMNS), DOCUMENTS).ask("invoices from Hooli in 2025", reading)

    assert request.fields == COLUMNS


@pytest.mark.asyncio
async def test_without_profile_columns_the_request_names_them_all():
    reading = _reading().model_copy(update={"fields": "amount, date"})

    request, _, _ = await _Run(_with_columns(""), DOCUMENTS).ask("amount and date of every invoice", reading)

    assert request.fields == "amount, date"


@pytest.mark.asyncio
async def test_the_answer_names_the_profiles_columns_above_the_table():
    run_context = _Thread()
    await ExtractionRequestForm.confirm(run_context, _reading().with_profile_columns(COLUMNS))
    extracted = RecordsExtractedEvent(extraction_id="x", table="| a |", summary="**Files:** 1", row_count=1)
    displayer = MagicMock()
    displayer.display_chunk = AsyncMock()

    with patch(SCOPE_OF, return_value=KnowledgeDocumentRunScope(collections=[])):
        answer = await KnowledgeExtractionAgent().complete_step(
            extracted,
            MagicMock(query="invoices"),
            MagicMock(knowledge_references=[], locale="en"),
            agent_config=_with_columns(COLUMNS),
            displayer=displayer,
            t=T,
            run_context=run_context,
        )

    streamed = answer.stop.output_messages[-1].content
    assert f"- **Columns from the profile:** {COLUMNS}" in streamed.split("\n\n")[0].splitlines()
