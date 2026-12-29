from typing import Annotated

from pydantic import BaseModel, Field
from swiss_ai_hub.core.infrastructure import SandboxCopyOutcome


class KnowledgeDocumentCopyReport(BaseModel):
    """What one call copied into the code sandbox and what it left out, as the model reads it."""

    placed: Annotated[
        dict[SandboxCopyOutcome, list[str]],
        Field(description="Paths relative to the conversation's folder, by what happened to the copy."),
    ] = {}
    skipped: Annotated[
        dict[str, list[str]], Field(description="Documents without a copy, by the reason worded for the model.")
    ] = {}
    missing_ids: Annotated[list[str], Field(description="Requested ids the call selected no document for.")] = []
    truncated_at: Annotated[
        int | None, Field(description="How many documents a call copies at most, when more were selected.")
    ] = None

    def add_placed(self, outcome: SandboxCopyOutcome, path: str) -> None:
        self.placed.setdefault(outcome, []).append(path)

    def add_skipped(self, reason: str, path: str) -> None:
        self.skipped.setdefault(reason, []).append(path)

    @property
    def new_paths(self) -> list[str]:
        """The files this call wrote, which the user is told about."""
        return [
            *self.placed.get(SandboxCopyOutcome.COPIED, []),
            *self.placed.get(SandboxCopyOutcome.UPDATED, []),
        ]

    def describe(self) -> str:
        """What is missing comes before the list of files, so a result cut to the loop's room never hides it."""
        lines = [f"Of the files asked for, {sum(map(len, self.placed.values()))} are in the code sandbox."]
        if self.truncated_at is not None:
            others = (
                f"Call again with the ids left out: {', '.join(self.missing_ids)}."
                if self.missing_ids
                else "Narrow path_glob and call again for the others, or say what is missing."
            )
            lines.append(
                f"INCOMPLETE: more than {self.truncated_at} documents match and only the first {self.truncated_at} "
                f"by path were taken. {others}"
            )
        elif self.missing_ids:
            lines.append(
                "Not copied, since no document you may read here has these ids within the path_glob and collection "
                "given, or it is still being ingested: "
                f"{', '.join(self.missing_ids)}."
            )
        lines.extend(self._group(f"Not copied, {reason}:", paths) for reason, paths in self.skipped.items())
        if self.placed:
            lines.append(
                "Paths are relative to this conversation's folder, where run_command starts. Write results outside "
                "copies/, which is not backed up."
            )
        headings = {
            SandboxCopyOutcome.KEPT: "Kept as it is, since the file seems to have been changed in the sandbox and may "
            "differ from the document; delete it and copy again for the document's own content:",
            SandboxCopyOutcome.COPIED: "Copied:",
            SandboxCopyOutcome.UPDATED: "Copied again, in place of an earlier copy:",
            SandboxCopyOutcome.UNCHANGED: "Already there and up to date:",
        }
        lines.extend(
            self._group(heading, self.placed[outcome])
            for outcome, heading in headings.items()
            if outcome in self.placed
        )
        return "\n".join(lines)

    @staticmethod
    def _group(heading: str, paths: list[str]) -> str:
        return "\n".join([heading, *(f"- {path}" for path in paths)])
