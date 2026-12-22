from typing import Annotated, Self

from pydantic import BaseModel, Field


class AccessRulesRecordOutcome(BaseModel):
    """A record's rules after one action, so the dialog can switch actions without recomputing anything itself."""

    rules: Annotated[list[str], Field(description="The record's rules after the action.")]
    rules_added: Annotated[list[str], Field(description="Rules the action adds.")] = []
    rules_removed: Annotated[list[str], Field(description="Rules the action removes.")] = []
    description: Annotated[
        str | None,
        Field(description="The role's description after the action, when the action sets or changes it."),
    ] = None

    @classmethod
    def from_rules(cls, current: list[str], rules: list[str], description: str | None = None) -> Self:
        return cls(
            rules=rules,
            rules_added=[rule for rule in rules if rule not in current],
            rules_removed=[rule for rule in current if rule not in rules],
            description=description,
        )

    @property
    def changes_anything(self) -> bool:
        return bool(self.rules_added or self.rules_removed or self.description is not None)
