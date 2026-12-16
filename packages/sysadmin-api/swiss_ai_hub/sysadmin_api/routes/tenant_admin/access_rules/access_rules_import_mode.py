from enum import StrEnum


class AccessRulesImportMode(StrEnum):
    """How an import treats rules a tenant or one of its roles already holds. Neither mode deletes a role."""

    ADD = "add"
    REPLACE = "replace"
