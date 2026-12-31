import asyncio
import glob
import posixpath
import uuid
from collections.abc import Container
from typing import Annotated, Self

from redis.asyncio import Redis
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.events.agent import SandboxFileDisplayedEvent, UserUploadedFile
from swiss_ai_hub.core.generative_ai import ExtractionFileStore
from swiss_ai_hub.core.infrastructure import (
    ConversationAttachments,
    OpenTerminalClient,
    OpenTerminalError,
    SandboxCopies,
    SandboxHomePath,
    create_s3_client,
)
from swiss_ai_hub.core.persistence import OpenWebuiAccountEntity
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext

# Kept apart from upload ids in the folder's record of placed files, so a table never stands in for an upload.
TABLE_ID_PREFIX = "extracted-table:"
TABLE_NAME_ID_CHARACTERS = 6


class SandboxWorkspace:
    """Where a run's sandbox tools work: the asking user's sandbox home, in a folder of its own per conversation.

    The folder holds the files attached to the conversation and every row of the tables extracted in it, as CSV, so
    code can work on them without the user attaching them again, and relative paths resolve against it. Every write
    goes through the sandbox's API, never around it.
    """

    def __init__(
        self,
        client: OpenTerminalClient,
        user: UserIdentity,
        topic: AgentInstanceTopic,
        files: list[UserUploadedFile],
        tables: list[ExtractedTableEntry] | None = None,
    ) -> None:
        self.client = client
        self._user = user
        self._topic = topic
        self._files = files
        self._tables = tables or []
        self.folder = ConversationAttachments(client, topic.thread_id).folder

    @classmethod
    def of(cls, context: ToolContext, tables: list[ExtractedTableEntry] | None = None) -> Self:
        return cls.for_user(context.user, context.topic, context.files, tables)

    @classmethod
    def for_user(
        cls,
        user: UserIdentity | None,
        topic: AgentInstanceTopic | None,
        files: list[UserUploadedFile],
        tables: list[ExtractedTableEntry] | None = None,
    ) -> Self:
        """The user's workspace in this conversation, for a step running code without a tool loop as much as a tool."""
        if user is None or topic is None:
            raise OpenTerminalError("The code sandbox needs a signed-in user in a conversation.")
        openwebui_id = OpenWebuiAccountEntity.openwebui_id_of(user.id)
        if openwebui_id is None:
            raise OpenTerminalError("This user has no code sandbox yet; it is set up with their chat account.")
        return cls(OpenTerminalClient(openwebui_id), user, topic, files, tables)

    def path(self, path: str) -> str:
        """A path as the sandbox resolves it, relative to the home: given relative to the conversation folder, or as
        `~/…` relative to the home; anything outside the home is refused."""
        return SandboxHomePath.of(path, self.folder)

    @staticmethod
    def table_filename(extraction_id: str, filename: str) -> str:
        """The name a table gets in the folder, which the tool result names: tables of one day or one period share a
        filename, and a taken name would otherwise be placed as `name (2)`, where the model would never look."""
        stem, extension = posixpath.splitext(filename)
        return f"{stem}_{extraction_id[-TABLE_NAME_ID_CHARACTERS:]}{extension}"

    async def missing_tables(
        self,
        text: Annotated[str, "The command and its output: a script names the file only in the error it ends with."],
        present: Annotated[
            Container[str], "The folder's files, before the command where known: it may move or delete one."
        ],
    ) -> list[tuple[ExtractedTableEntry, Annotated[bool, "Whether its rows are still stored"]]]:
        """The tables whose file the text names but the folder and its subfolders lack: expired before it was placed,
        or deleted by the user, which is never undone though the rows stay stored until they expire. One extracted for
        another person is missing on purpose, not gone."""
        named = {self.table_filename(table.extraction_id, table.file.filename): table for table in self._tables}
        missing = [table for name, table in named.items() if name in text and name not in present]
        moved = await asyncio.gather(*(self._in_a_subfolder(table) for table in missing))
        missing = [table for table, elsewhere in zip(missing, moved, strict=True) if not elsewhere]
        owned = await asyncio.gather(*(ExtractionFileStore.owned_by(table.file, self._user) for table in missing))
        return [(table, mine is True) for table, mine in zip(missing, owned, strict=True) if mine is not False]

    async def _in_a_subfolder(self, table: ExtractedTableEntry) -> bool:
        name = self.table_filename(table.extraction_id, table.file.filename)
        found = await self.client.glob(glob.escape(name), self.folder)
        return bool(found.get("matches"))

    async def prepare(self) -> None:
        """Place the conversation's attached files and extracted tables in its folder, each once, before the code
        works on them. Only tables not placed yet are looked up in storage, so a call with nothing new to place does
        not depend on it; one that expired is left out rather than failing the call, and so is one extracted for
        another person in a shared conversation, whose rows its download link would refuse this user too."""
        attachments = ConversationAttachments(self.client, self._topic.thread_id)
        files = {file.file_id: file.filename for file in self._files}
        await attachments.place(files | await self._stored_tables(attachments), self._read)

    def copies(self, redis: Redis) -> SandboxCopies:
        """Copies of files stored elsewhere, in a subfolder of this conversation's folder; use as a context manager."""
        return SandboxCopies(self.client, self._topic.thread_id, redis)

    async def _stored_tables(self, attachments: ConversationAttachments) -> dict[str, str]:
        if not self._tables:
            return {}
        placed = await attachments.placed()
        unplaced = [table for table in self._tables if f"{TABLE_ID_PREFIX}{table.extraction_id}" not in placed]
        owned = await asyncio.gather(*(ExtractionFileStore.owned_by(table.file, self._user) for table in unplaced))
        return {
            f"{TABLE_ID_PREFIX}{table.extraction_id}": self.table_filename(table.extraction_id, table.file.filename)
            for table, mine in zip(unplaced, owned, strict=True)
            if mine
        }

    async def keep(self, path: str) -> SandboxFileDisplayedEvent:
        """Copy a sandbox file into our storage, so what the user was shown outlives the sandbox."""
        return await self.keep_content(path, *await self.client.view(self.path(path)))

    async def keep_content(self, path: str, content: bytes, content_type: str) -> SandboxFileDisplayedEvent:
        filename = posixpath.basename(path.rstrip("/"))
        kept = UserUploadedFile(filename=filename, file_type=content_type, file_id=str(uuid.uuid4()))
        bucket, key = kept.resolve_s3_location(self._topic.agent_class, self._topic.agent_id)
        await asyncio.to_thread(
            create_s3_client().put_object, Bucket=bucket, Key=key, Body=content, ContentType=content_type
        )
        return SandboxFileDisplayedEvent(
            path=self.path(path),
            filename=filename,
            content_type=content_type,
            size=len(content),
            bucket=bucket,
            key=key,
        )

    async def _read(self, file_id: str, _filename: str) -> bytes:
        if file_id.startswith(TABLE_ID_PREFIX):
            extraction_id = file_id.removeprefix(TABLE_ID_PREFIX)
            table = next(table for table in self._tables if table.extraction_id == extraction_id)
            return await asyncio.to_thread(self._download, table.file.bucket, table.file.key)
        file = next(file for file in self._files if file.file_id == file_id)
        bucket, key = file.resolve_s3_location(self._topic.agent_class, self._topic.agent_id)
        return await asyncio.to_thread(self._download, bucket, key)

    @staticmethod
    def _download(bucket: str, key: str) -> bytes:
        return create_s3_client().get_object(Bucket=bucket, Key=key)["Body"].read()
