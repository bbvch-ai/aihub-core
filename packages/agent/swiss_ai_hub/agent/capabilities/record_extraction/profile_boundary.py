from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.type_boundary import TypeBoundary

_MESSAGES = "agent.record_extraction.request"


class ProfileBoundary:
    """What the user is told about the condition in the profile's instructions: a line naming it, or, for a request
    that contradicts it, that nothing was read. An empty table would read as "there are no such documents"."""

    @staticmethod
    def refusal(reading: ExtractionRequestAnswer, t: LocaleHandler) -> str | None:
        """None when the request may go ahead. A contradiction the model misses still reads nothing outside the
        profile, since the profile's condition is joined to the request's by code."""
        profile = reading.profile_condition
        if profile is None or profile.is_empty:
            return None
        every_type_is_outside = not profile.allowed_types(reading.document_types)
        outside_types = TypeBoundary.names(reading.document_types) if every_type_is_outside else ""
        requested = (reading.profile_conflict or "").strip() or outside_types
        if not requested:
            return None
        return t(f"{_MESSAGES}.profile_conflict", profile=profile.text(t), requested=requested)

    @staticmethod
    def lines(reading: ExtractionRequestAnswer, t: LocaleHandler) -> list[str]:
        profile = reading.profile_condition
        if profile is None or profile.is_empty:
            return []
        return [t(f"{_MESSAGES}.understood_profile_condition", condition=profile.text(t))]
