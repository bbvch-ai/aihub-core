"""`LLMStopEvent.notes` keeps what the user saw as notices for a calling agent, which reads them after the answer;
clients show the answer from `output_messages` and never read them."""

from swiss_ai_hub.core.events.agent.control.stop.refusal_reason import RefusalReason
from swiss_ai_hub.core.events.agent.control.stop.refusal_stop_event import RefusalStopEvent
from swiss_ai_hub.core.events.agent.semantic.llm.llm_stop_event import LLMStopEvent
from swiss_ai_hub.core.events.agent.semantic.llm.message import Message
from swiss_ai_hub.core.events.base_event import BaseEvent

NOTES = ["The query read “defects” as the issue type Bug.", "This answer did not read the tickets' comments."]


def _said(text: str) -> list[Message]:
    return [Message.from_string(role="assistant", content=text, name="m")]


def test_a_calling_agent_reads_the_notes_after_the_answer():
    stop = LLMStopEvent(output_messages=_said("Three bugs were fixed."), notes=NOTES)

    assert stop.answer_text() == "\n\n".join(["Three bugs were fixed.", *NOTES])
    assert stop.output_messages[-1].content == "Three bugs were fixed."


def test_a_refusal_without_text_hands_over_its_notes_alone():
    stop = RefusalStopEvent(reason=RefusalReason.NO_MATCHES, output_messages=_said(""), notes=NOTES)

    assert stop.answer_text() == "\n\n".join(NOTES)


def test_an_answer_in_a_schema_stays_the_json_alone():
    stop = LLMStopEvent(output_messages=_said('{"count": 3}'), structured_output={"count": 3}, notes=NOTES)

    assert stop.answer_text() == '{"count": 3}'


def test_without_notes_the_answer_text_is_unchanged():
    assert LLMStopEvent(output_messages=_said("Three bugs.")).answer_text() == "Three bugs."
    assert LLMStopEvent().answer_text() is None


def test_the_notes_survive_a_round_trip_through_the_broker():
    stop = RefusalStopEvent(reason=RefusalReason.NO_MATCHES, output_messages=_said("No tickets match."), notes=NOTES)

    restored = BaseEvent.deserialize_event(stop.model_dump_json())

    assert isinstance(restored, RefusalStopEvent)
    assert restored.notes == NOTES
