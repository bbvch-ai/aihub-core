from enum import StrEnum
from typing import Self


class ToolApprovalPolicy(StrEnum):
    """When the user must approve a tool call before it runs.

    A remembered approval covers the tool, not one set of arguments, and, when the user chose so, the tools it names
    as covered. A tool that asks for every call never carries an approval over: approving one command must not approve
    whatever comes next unless the user allowed it for the answer or the conversation.
    """

    NEVER = "never"
    EVERY_CALL = "every_call"
    ONCE_PER_RUN = "once_per_run"
    ONCE_PER_THREAD = "once_per_thread"

    def stricter(self, other: Self) -> Self:
        """The policy that asks the user more often of the two."""
        order = (self.NEVER, self.ONCE_PER_THREAD, self.ONCE_PER_RUN, self.EVERY_CALL)
        return max(self, type(self)(other), key=order.index)
