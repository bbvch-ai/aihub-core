from enum import StrEnum


class NoticeKind(StrEnum):
    """What a notice is about, so a client can pick its icon and a test can tell notices apart without reading text."""

    ANONYMISED = "anonymised"
    NO_ACCESSIBLE_KNOWLEDGE = "no_accessible_knowledge"
    SKIPPED_KNOWLEDGE = "skipped_knowledge"
    STOPPED_EARLY = "stopped_early"
    UNREADABLE_FILES = "unreadable_files"
    UNREADABLE_WEB_PAGES = "unreadable_web_pages"
