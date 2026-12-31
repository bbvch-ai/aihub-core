from typing import Annotated, Literal

from pydantic import BaseModel, Field

TableFunction = Literal["count", "sum", "min", "max", "average"]


class TableMeasure(BaseModel):
    """One figure an aggregation computes over the rows that meet its conditions, for every group."""

    function: Annotated[
        TableFunction,
        Field(description="count: how many rows; sum, min, max, average: over the numbers of `column`."),
    ]
    column: Annotated[str | None, Field(description="The column as the table names it; leave it out for count.")] = None
