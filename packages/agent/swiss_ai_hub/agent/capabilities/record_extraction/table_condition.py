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
    number or date."""

    column: Annotated[str, Field(description="The column as the table names it.")]
    operator: Annotated[
        TableOperator,
        Field(
            description="contains, equals and their not_ forms compare text, equals two numbers by value; matches is "
            "a regular expression (alternatives with |); above, at_least, below and at_most compare numbers, "
            "or dates by day: a period takes at_least its first day and at_most its last."
        ),
    ]
    value: Annotated[str, Field(description="The text, pattern, number or date (YYYY-MM-DD) to compare with.")]
