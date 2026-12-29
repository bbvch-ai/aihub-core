from enum import StrEnum


class AccessRulesRecordStatus(StrEnum):
    """How the tenant-level rules or a role compare between the file and the tenant."""

    NEW = "new"
    DIFFERS = "differs"
    SAME = "same"
    NOT_IN_FILE = "not_in_file"
