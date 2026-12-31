from typing import Any

from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions

PURPOSE_CHARACTERS = 300


class ToolCallPurpose:
    """What the model says a call is for, in its own words, for the user to read next to the call itself.

    The model writes it, so a document it read can write it too: it is always labelled as the assistant's own
    unchecked description, kept to one line and never consulted for whether or how a call is approved.
    """

    @staticmethod
    def for_prompt(arguments: dict[str, Any], options: ToolOptions, t: LocaleHandler) -> str | None:
        purpose = ToolCallPurpose._one_line(arguments, options)
        return t("agent.tool_loop.approval.purpose", purpose=purpose) if purpose else None

    @staticmethod
    def for_status(arguments: dict[str, Any], options: ToolOptions, t: LocaleHandler) -> str | None:
        purpose = ToolCallPurpose._one_line(arguments, options)
        return t("agent.tool_loop.status.purpose", purpose=purpose) if purpose else None

    @staticmethod
    def _one_line(arguments: dict[str, Any], options: ToolOptions) -> str | None:
        """One line, since a line break would let the text pass for the dialog's own words, and short, since it is a
        hint and not the call."""
        value = arguments.get(options.purpose_argument) if options.purpose_argument else None
        if not isinstance(value, str):
            return None
        line = " ".join(value.split())
        if len(line) > PURPOSE_CHARACTERS:
            return line[: PURPOSE_CHARACTERS - 1].rstrip() + "…"
        return line or None
