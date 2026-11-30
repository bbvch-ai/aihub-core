"""What an asking agent learns of a start event: an input schema only where a model can fill the event in."""

from typing import Annotated

from pydantic import Field

from swiss_ai_hub.core.events.agent.control.start.cron_start_event import CronStartEvent
from swiss_ai_hub.core.events.agent.control.start.start_event import StartEvent
from swiss_ai_hub.core.events.agent.control.start.rag_start_event import RAGStartEvent
from swiss_ai_hub.core.events.agent.user.user_message_event import UserMessageEvent
from swiss_ai_hub.core.events.discovery.event_specs import EventSpecs
from swiss_ai_hub.core.rpc.models import CallableStartEvent


class InvoiceCheckEvent(StartEvent):
    """Checks one invoice against its order."""

    invoice_number: Annotated[int, Field(description="The invoice's number.")]
    description: Annotated[str, Field(description="A field named like a schema keyword.")] = ""


def test_an_event_a_model_can_fill_in_carries_its_inputs_and_purpose():
    event = CallableStartEvent.from_specs(EventSpecs.from_event_class(InvoiceCheckEvent))

    assert event.is_fillable
    assert event.purpose == "Checks one invoice against its order."
    assert set(event.input_schema["properties"]) == {"invoice_number", "description"}


def test_chat_schedule_and_inline_file_events_go_by_name_only():
    for event_class in (UserMessageEvent, CronStartEvent, RAGStartEvent):
        event = CallableStartEvent.from_specs(EventSpecs.from_event_class(event_class))

        assert (event.event_name, event.input_schema, event.purpose) == (event_class.__name__, None, None)


def test_annotations_differing_between_the_two_schemas_are_no_conversion():
    spec = EventSpecs.from_event_class(InvoiceCheckEvent)
    renamed = {**spec.api_input_schema["properties"]["invoice_number"], "title": "Other", "description": "Other"}
    spec.api_input_schema["properties"]["invoice_number"] = renamed

    assert CallableStartEvent.from_specs(spec).is_fillable


def test_a_field_whose_type_differs_is_a_conversion():
    spec = EventSpecs.from_event_class(InvoiceCheckEvent)
    spec.api_input_schema["properties"]["invoice_number"] = {"type": "string"}

    assert not CallableStartEvent.from_specs(spec).is_fillable
