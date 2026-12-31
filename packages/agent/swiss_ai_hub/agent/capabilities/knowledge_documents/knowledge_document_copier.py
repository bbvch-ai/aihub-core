import hashlib
import posixpath
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Annotated, Literal

from swiss_ai_hub.core.generative_ai import (
    KnowledgeDocumentNotFoundError,
    KnowledgeDocumentOriginals,
    KnowledgeDocumentPendingError,
    KnowledgeDocumentReader,
    KnowledgeDocumentSummary,
)
from swiss_ai_hub.core.infrastructure import OpenTerminalError, OpenTerminalSettings, SandboxCopies, SandboxCopyOutcome

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_copy_report import (
    KnowledgeDocumentCopyReport,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)

type KnowledgeCopyContent = Literal["original", "text", "both"]

# The sandbox home is shared by all of a user's conversations and copies are held in memory on the way, so one call
# stays far below what either could take.
MAX_TOTAL_BYTES = 200_000_000
KNOWLEDGE_FOLDER = "knowledge"
_TEXT_SUFFIX = ".md"
_NO_ROOM = (
    "since the code sandbox, whose space all users share, is almost full; calling again only helps once files were "
    "deleted there, such as copies in older chats, which the user can delete in My Files"
)
_GONE = "since they are being ingested again or were removed"


class _TotalSizeReachedError(Exception):
    """Raised instead of fetching a file the call has no room left for."""


class KnowledgeDocumentCopier:
    """Copies knowledge documents into a conversation's sandbox folder, one at a time so that only one is in memory.

    A document that cannot be copied is reported and the others still are. A sandbox or storage that is down fails the
    call instead: naming every document as skipped would read as if the documents were the problem.
    """

    def __init__(
        self,
        copies: SandboxCopies,
        scope: Annotated[KnowledgeDocumentRunScope, "The scope the documents were selected in"],
        report: Annotated[KnowledgeDocumentCopyReport, "Filled as the copies are made, so a call that fails has it"],
    ) -> None:
        self._copies = copies
        self._scope = scope
        self._max_file_bytes = OpenTerminalSettings().MAX_FILE_BYTES
        self._fetched_bytes = 0
        self._report = report

    async def copy(self, document: KnowledgeDocumentSummary, content: KnowledgeCopyContent) -> None:
        if content in ("original", "both"):
            await self._copy_original(document, with_text=content == "both")
        if content in ("text", "both"):
            await self._copy_text(document)

    async def _copy_original(self, document: KnowledgeDocumentSummary, with_text: bool) -> None:
        original = await KnowledgeDocumentOriginals.find(document)
        if original is None:
            offer = "" if with_text else "; call again with content='text'"
            self._report.add_skipped(f"since only their text is stored{offer}", self._path(document))
            return
        path = self._path(document)
        await self._place(
            path,
            path,
            original.version,
            original.size,
            lambda: KnowledgeDocumentOriginals.download(original),
        )

    async def _copy_text(self, document: KnowledgeDocumentSummary) -> None:
        path = f"{self._path(document)}{_TEXT_SUFFIX}"
        try:
            loaded = await KnowledgeDocumentReader.load_document([document.collection], document.id)
        except (KnowledgeDocumentPendingError, KnowledgeDocumentNotFoundError):
            self._report.add_skipped(_GONE, path)
            return
        text = loaded.text.encode()
        if not text.strip():
            self._report.add_skipped("since no text was found in them", path)
            return

        async def read() -> bytes:
            return text

        await self._place(path, self._path(document), hashlib.sha256(text).hexdigest(), len(text), read)

    async def _place(
        self, path: str, source: str, version: str, size: int, read: Callable[[], Awaitable[bytes]]
    ) -> None:
        if size > self._max_file_bytes:
            self._report.add_skipped(f"since a file may hold at most {self._megabytes(self._max_file_bytes)} MB", path)
            return
        try:
            outcome = await self._copies.place(path, source, version, size, lambda: self._fetch(size, read))
        except _TotalSizeReachedError:
            self._report.add_skipped(
                f"since one call copies at most {self._megabytes(MAX_TOTAL_BYTES)} MB; call again for these", path
            )
        except KnowledgeDocumentNotFoundError:
            self._report.add_skipped(_GONE, path)
        except OpenTerminalError as error:
            # The sandbox answers 500 to a path it cannot create, while one that is down gives a gateway error.
            if error.status_code > HTTPStatus.INTERNAL_SERVER_ERROR:
                raise
            self._report.add_skipped(f"since the code sandbox refused them ({error})", path)
        else:
            placed = posixpath.join(SandboxCopies.FOLDER, path)
            if outcome is SandboxCopyOutcome.NO_ROOM:
                self._report.add_skipped(_NO_ROOM, path)
            elif outcome is SandboxCopyOutcome.TAKEN:
                self._report.add_skipped(
                    "since another document's copy has that path; delete that copy first if you need this one", placed
                )
            else:
                self._report.add_placed(outcome, placed)

    async def _fetch(self, size: int, read: Callable[[], Awaitable[bytes]]) -> bytes:
        """Counted here rather than before placing: a copy that is already up to date fetches nothing."""
        if self._fetched_bytes + size > MAX_TOTAL_BYTES:
            raise _TotalSizeReachedError
        self._fetched_bytes += size
        return await read()

    def _path(self, document: KnowledgeDocumentSummary) -> str:
        return posixpath.join(KNOWLEDGE_FOLDER, self._scope.identifier_of(document.collection), document.path)

    @staticmethod
    def _megabytes(size: int) -> int:
        return size // 1_000_000
