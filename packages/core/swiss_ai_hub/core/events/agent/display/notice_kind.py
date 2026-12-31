from enum import StrEnum


class NoticeKind(StrEnum):
    """What a notice is about, so a client can pick its icon and a test can tell notices apart without reading text."""

    ANONYMISED = "anonymised"
    ANSWER_CUT_SHORT = "answer_cut_short"
    FIELDS_NOT_READ = "fields_not_read"
    KNOWLEDGE_COPIED = "knowledge_copied"
    NO_ACCESSIBLE_KNOWLEDGE = "no_accessible_knowledge"
    PARTLY_READ_DOCUMENTS = "partly_read_documents"
    QUERY_READING = "query_reading"
    SKIPPED_KNOWLEDGE = "skipped_knowledge"
    STOPPED_EARLY = "stopped_early"
    UNREADABLE_FILES = "unreadable_files"
    UNREADABLE_WEB_PAGES = "unreadable_web_pages"
