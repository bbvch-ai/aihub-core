"""What one row stands for travels from the request to the design of the columns, and the user sees it: general columns
such as number, date and amount otherwise split an invoice into its line items."""

import pytest
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent
from swiss_ai_hub.core.generative_ai import RecordField, RecordSchema

from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction import RecordExtraction
from swiss_ai_hub.agent.capabilities.record_extraction.sample_awaiting_confirmation import SampleAwaitingConfirmation
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tests.test_profile_columns import _reading
from swiss_ai_hub.agent.capabilities.tests.test_type_boundary import LISTING, _scope
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
SCHEMA = RecordSchema(
    fields=[RecordField(name="amount", type="number", description="Final total")], record_kind="invoice"
)


def _request(kind: str | None = "invoice") -> ExtractRecordsEvent:
    reading = _reading("number, date, amount").model_copy(update={"record_kind": kind})
    request = WholeScopeRequest.extraction_of(reading, _scope(), LISTING, T)
    assert isinstance(request, ExtractRecordsEvent)
    return request


def test_the_extraction_carries_what_a_row_stands_for():
    assert _request().record_kind == "invoice"
    assert _request(None).record_kind is None


def test_a_confirmed_sample_keeps_what_a_row_stands_for():
    request = _request()
    waiting = SampleAwaitingConfirmation.of(request, SCHEMA, 90)
    restored = SampleAwaitingConfirmation.model_validate(waiting.model_dump(mode="json"))
    confirming = RecordExtraction.confirm_sample(request.collections)

    assert restored.record_schema.record_kind == "invoice"
    assert restored.as_request(confirming).record_kind == "invoice"


@pytest.mark.parametrize(
    ("locale", "line"),
    [("en", "One row per"), ("de", "Eine Zeile pro"), ("fr", "Une ligne par"), ("it", "Una riga per")],
)
def test_the_understood_request_names_what_a_row_stands_for(locale: str, line: str):
    reading = _reading("amount").model_copy(update={"record_kind": "invoice"})
    t = AgentLocaleHandler(locale)

    assert line in UnderstoodRequest.text(reading, _scope(), False, t)
    assert "invoice" in UnderstoodRequest.text(reading, _scope(), False, t)
    assert line not in UnderstoodRequest.text(_reading("amount"), _scope(), False, t)
