from enum import StrEnum


class JiraCustomFieldKind(StrEnum):
    """What a custom field holds, as far as it can be shown, counted or summed. It decides what a value is read as."""

    NUMBER = "number"
    """A `Decimal`, or None."""

    TEXT = "text"
    """Raw text, or None."""

    OPTION = "option"
    """The chosen options or labels as a list, whether one or several can be chosen; "A / B" for one of two levels."""

    DATE = "date"
    """A `date`, a `datetime` in the account's time zone, or None."""

    PERSON = "person"
    """A list of `JiraPerson`, whether one or several can be chosen."""

    SPRINT = "sprint"
    """Every `JiraSprint` the ticket was ever in, as a list in Jira's order, which is not the order of time."""
