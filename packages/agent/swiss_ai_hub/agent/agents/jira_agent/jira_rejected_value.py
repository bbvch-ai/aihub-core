from collections.abc import Sequence
from typing import Annotated

from pydantic import BaseModel, Field


class JiraRejectedValue(BaseModel):
    """A value of a condition the model wrote that Jira said it does not know, with the clause it stood in.

    The correction may then drop, narrow, replace or move it, and the answer model, which sees only the final
    condition, never told the user so. Kept per turn, so the answer can say what became of each value the user named.
    """

    field: Annotated[str, Field(description="The field as Jira names it, e.g. component or issuetype.")]
    value: Annotated[str, Field(description="The value as the condition wrote it.")]
    negated: Annotated[bool, Field(description="Whether the clause excluded the value, by its operator or a NOT.")]
    clause_values: Annotated[list[str], Field(description="Every value of the clause the value stood in.")]
    missing_field: Annotated[
        bool, Field(description="Whether Jira rejected the field itself rather than the value.")
    ] = False

    def named_in(self, texts: Annotated[Sequence[str], "What the user wrote"]) -> bool:
        """The test `JiraUnknownValue.named_in` applies to a version or project: "features" names Feature."""
        wanted = self.value.casefold()
        return bool(wanted) and any(wanted in text.casefold() for text in texts)
