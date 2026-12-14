from typing import Annotated, Literal

from pydantic import BaseModel, Field

TableOperator = Literal[
    "contains",
    "not_contains",
    "equals",
    "not_equals",
    "matches",
    "not_matches",
    "above",
    "at_least",
    "below",
    "at_most",
]


class TableCondition(BaseModel):
    """A condition a row must meet to be counted: on its text, ignoring case, accents and repeated spaces, or on its
    number."""

    column: Annotated[str, Field(description="The column as the table names it.")]
    operator: Annotated[
        TableOperator,
        Field(
            description="contains, equals and their not_ forms compare text, equals two numbers by value; matches is "
            "a regular expression (alternatives with |); above, at_least, below and at_most compare numbers."
        ),
    ]
    value: Annotated[str, Field(description="The text, pattern or number to compare with.")]
