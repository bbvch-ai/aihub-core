from collections import defaultdict
from collections.abc import Callable
from typing import Annotated, Any, ClassVar, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import ChatFeature
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy


class ToolOptions(BaseModel):
    """How a tool presents itself to users and when its calls need approval; the model sees only its schema.

    Attach it to a tool function with `@ToolOptions.of(...)`, or set a capability's `tool_options`.
    """

    ATTRIBUTE: ClassVar[str] = "_aihub_tool_options"

    label: Annotated[LocaleString | None, Field(description="The tool's name as users read it.")] = None
    approval_summary: Annotated[
        LocaleString | None,
        Field(description="What a call does, for the approval prompt, with {argument} placeholders."),
    ] = None
    default_approval: Annotated[
        ToolApprovalPolicy, Field(description="When calls need approval unless the profile says otherwise.")
    ] = ToolApprovalPolicy.NEVER
    approve_every_call: Annotated[
        bool, Field(description="Whether an approval never carries over to the tool's next call.")
    ] = False
    chat_feature: Annotated[
        ChatFeature | None, Field(description="The chat toggle the tool needs switched on, if any.")
    ] = None
    list_arguments: Annotated[
        bool, Field(description="Whether the approval prompt lists the call's arguments under its own summary.")
    ] = False
    purpose_argument: Annotated[
        str | None,
        Field(description="The argument in which the model says what a call is for; shown to the user, never trusted."),
    ] = None
    approval_covers: Annotated[
        list[str],
        Field(
            description=(
                "Tools a remembered approval of this one also lets through, unless they ask more often than it lasts; "
                "one-way on purpose."
            )
        ),
    ] = []

    @classmethod
    def of(cls, **options: Any) -> Callable[[Callable], Callable]:
        """Decorates a tool function, e.g. a method listed in a `BaseToolSpec`'s `spec_functions`."""

        def attach(function: Callable) -> Callable:
            setattr(function, cls.ATTRIBUTE, cls(**options))
            return function

        return attach

    @classmethod
    def of_function(cls, function: Callable | None) -> Self:
        return getattr(function, cls.ATTRIBUTE, None) or cls()

    def label_in(self, name: str, locale: str) -> str:
        return self.label.in_locale(locale) if self.label else name.replace("_", " ")

    def summary_in(self, arguments: dict[str, Any], locale: str) -> str:
        """
        The call in words for the approval prompt; its arguments one per line when the tool renders none, or under
        the summary when it names only part of what the call sends. The model's own description of the call is left
        out: the prompt shows it apart, labelled as unchecked, and it must not pass for a part of the call here.
        """
        lines = self._argument_lines(arguments)
        if not self.approval_summary:
            return lines
        summary = self.approval_summary.in_locale(locale).format_map(defaultdict(str, arguments))
        return f"{summary}\n{lines}" if self.list_arguments and lines else summary

    def _argument_lines(self, arguments: dict[str, Any]) -> str:
        return "\n".join(f"- {key}: {value}" for key, value in arguments.items() if key != self.purpose_argument)
