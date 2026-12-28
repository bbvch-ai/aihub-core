from typing import Annotated

from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_parts import ExtractionRequestParts
from swiss_ai_hub.agent.capabilities.record_extraction.profile_boundary import ProfileBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.type_boundary import TypeBoundary

_MESSAGES = "agent.record_extraction.request"


class UnderstoodRequest:
    """The request as the agent read it, stated above the table so a misreading shows and a follow-up message can
    correct it: without the form, nobody confirmed the reading before the documents were read. With discovery it also
    says that the documents were searched for, and with which keywords, so some may be missing. The profile's columns
    and the condition in its instructions are named apart, so a reader tells what holds for every table from what this
    request added."""

    @staticmethod
    def text(
        reading: ExtractionRequestAnswer,
        scope: KnowledgeDocumentRunScope,
        searches: bool,
        t: LocaleHandler,
        profile_columns: Annotated[str | None, "The columns the profile's table always holds; None for none"] = None,
    ) -> str:
        collections = ", ".join(collection.label for collection in scope.collections)
        lines = [
            t(f"{_MESSAGES}.understood"),
            t(f"{_MESSAGES}.understood_collections", collections=collections),
            *UnderstoodRequest._types(scope, t),
            *([t(f"{_MESSAGES}.understood_profile_columns", columns=profile_columns)] if profile_columns else []),
            *ProfileBoundary.lines(reading, t),
            *ExtractionRequestParts.of(reading, t, searches).lines(t),
        ]
        if searches:
            lines.append(t(f"{_MESSAGES}.searched"))
        return "\n".join(f"- {line}" if index else line for index, line in enumerate(lines))

    @staticmethod
    def _types(scope: KnowledgeDocumentRunScope, t: LocaleHandler) -> list[str]:
        """The profile's types, the boundary every reading stays within; none when the profile reads every type. A
        strict profile reads no related or unclassified document, so the line does not offer them."""
        if not scope.restricting_types:
            return []
        types = TypeBoundary.names(scope.restricting_types)
        key = "understood_types_strict" if scope.strict_types else "understood_types"
        return [t(f"{_MESSAGES}.{key}", types=types)]
