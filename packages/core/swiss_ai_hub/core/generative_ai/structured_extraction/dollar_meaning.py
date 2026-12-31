from typing import Annotated, NamedTuple


class DollarMeaning(NamedTuple):
    """What the two answers a model gives for a `$` stand for in one document; None keeps an answer as it is."""

    us_dollar: Annotated[str | None, "For an answer of USD"] = None
    bare_dollar: Annotated[str | None, "For an answer of `$`"] = None
