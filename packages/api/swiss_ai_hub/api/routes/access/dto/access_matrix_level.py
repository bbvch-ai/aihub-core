from enum import StrEnum
from typing import Self

from swiss_ai_hub.core.auth import AccessLevel


class AccessMatrixLevel(StrEnum):
    """A cell's access level as a string, because ``AccessLevel`` is an int enum and would reach the generated
    TypeScript client as bare numbers."""

    NONE = "none"
    USER = "user"
    ADMIN = "admin"

    @classmethod
    def from_access_level(cls, level: AccessLevel) -> Self:
        match level:
            case AccessLevel.ACCESS_ADMIN:
                return cls.ADMIN
            case AccessLevel.ACCESS_USER:
                return cls.USER
            case _:
                return cls.NONE

    @property
    def rank(self) -> int:
        """Orders the levels so the evaluator can cap one by another."""
        return list(AccessMatrixLevel).index(self)
