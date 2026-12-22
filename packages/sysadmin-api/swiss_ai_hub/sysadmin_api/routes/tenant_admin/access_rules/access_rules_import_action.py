from enum import StrEnum


class AccessRulesImportAction(StrEnum):
    """What an import does with one record of the file. No action deletes a role."""

    CREATE = "create"
    ADD = "add"
    REPLACE = "replace"
    SKIP = "skip"
