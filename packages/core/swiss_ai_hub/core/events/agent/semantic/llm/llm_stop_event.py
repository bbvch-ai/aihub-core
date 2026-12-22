from typing import Annotated, Any, ClassVar

from pydantic import Field

from swiss_ai_hub.core.i18n.locale_string import LocaleString

from ...control.stop.stop_event import StopEvent
from .llm_event import LLMEvent


class LLMStopEvent(LLMEvent, StopEvent):
    _display_name: ClassVar[LocaleString] = LocaleString.from_i18n_path("lib.events.semantic_llm_stop_event.name")
    _display_description: ClassVar[LocaleString] = LocaleString.from_i18n_path(
        "lib.events.semantic_llm_stop_event.description"
    )

    structured_output: Annotated[
        dict[str, Any] | None,
        Field(
            description="The answer parsed and validated against the `response_schema` the run was started with. "
            "The answer text holds the same JSON, so clients that read text only keep working.",
        ),
    ] = None
    notes: Annotated[
        list[str],
        Field(
            description="What the user was shown as notices about how this answer came about, in the run's locale. "
            "Clients show the answer from output_messages and never read this; a calling agent reads it after the "
            "answer.",
        ),
    ] = []

    def answer_text(self) -> str | None:
        """The answer, then its notes unlabelled, a form for code rather than for a model (`AgentTools` labels its own
        copy for a calling model); JSON alone when the run answered in a schema, so the notes never break it."""
        text = self.output_messages[-1].content if self.output_messages else None
        if self.structured_output is not None or not self.notes:
            return text
        return "\n\n".join([*([text] if text else []), *self.notes])
