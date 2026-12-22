from enum import StrEnum


class RefusalReason(StrEnum):
    """Why a conversational turn ended without an answer: because of its input, or because of what a live source it
    reads answered. Named for the outcome, not the source, so a caller can act on it whichever blueprint it called.
    RAG's retrieval outcomes stay on `RAGFailureStopEvent`."""

    CONDENSATION_EMPTY = "condensation_empty"
    IMAGES_NOT_ACCEPTED = "images_not_accepted"
    INPUT_TOO_LARGE = "input_too_large"
    OUT_OF_SCOPE = "out_of_scope"
    TOO_MANY_IMAGES = "too_many_images"
    INVALID_CONFIGURATION = "invalid_configuration"
    ACCESS_DENIED = "access_denied"
    INVALID_QUERY = "invalid_query"
    UNKNOWN_VALUE = "unknown_value"
    SOURCE_ANSWER_MALFORMED = "source_answer_malformed"
    SOURCE_UNAVAILABLE = "source_unavailable"
    NO_MATCHES = "no_matches"
    TOO_MANY_RESULTS = "too_many_results"
    SELECTION_TOO_LARGE = "selection_too_large"
    ITEM_TOO_LARGE = "item_too_large"
