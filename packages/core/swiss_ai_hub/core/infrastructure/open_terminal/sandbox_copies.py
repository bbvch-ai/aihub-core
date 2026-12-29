import logging
import posixpath
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Annotated, Self

from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import LockNotOwnedError

from swiss_ai_hub.core.infrastructure.open_terminal.conversation_attachments import ConversationAttachments
from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_client import OpenTerminalClient
from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_error import OpenTerminalError
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copy_outcome import SandboxCopyOutcome
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copy_record import SandboxCopyRecord
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_home_path import SandboxHomePath

logger = logging.getLogger(__name__)

_RECORDS = TypeAdapter(dict[str, SandboxCopyRecord])

# Renewed before every copy, so it only has to outlast one, and bounds how long a crashed call blocks the next.
_LOCK_SECONDS = 180
_LOCK_WAIT_SECONDS = 300

type _Stamp = tuple[int, float]


class SandboxCopies:
    """Copies of files that are stored elsewhere, in a subfolder of a conversation's sandbox folder.

    A copy follows its source until someone edits it: it is replaced when the source has another version, and left
    alone once its size or modification time differs from what was placed. A deleted copy is placed again, since each
    copy was asked for, unlike the attachments, which are placed on every call.

    The sandbox mirror skips the subfolder. The record of what was placed lies inside it for that reason: restored
    from the mirror without the copies, it would name files that are gone.

    Use it as a context manager, which loads the record and saves it once at the end, also when a copy failed. It holds
    a lock on the folder meanwhile: a model may ask for several copies at once, whose calls run side by side, even in
    different processes. Each would save the record without the others' copies, which then look edited for good.
    """

    FOLDER = "copies"
    RECORD = ".copies.json"

    def __init__(self, client: OpenTerminalClient, thread_id: str, redis: Redis) -> None:
        self._client = client
        self._root = posixpath.join(ConversationAttachments(client, thread_id).folder, self.FOLDER)
        self._records: dict[str, SandboxCopyRecord] = {}
        self._stamps: dict[str, dict[str, _Stamp]] = {}
        self._changed = False
        self._lock = redis.lock(f"sandbox-copies:{thread_id}", timeout=_LOCK_SECONDS)

    async def __aenter__(self) -> Self:
        if not await self._lock.acquire(blocking_timeout=_LOCK_WAIT_SECONDS):
            raise OpenTerminalError("Other files are still being copied in this conversation. Try again in a moment.")
        try:
            self._records = await self._load()
        except BaseException:
            await self._release()
            raise
        return self

    async def __aexit__(self, *_: object) -> None:
        try:
            if self._changed:
                await self._lock.reacquire()
                content = _RECORDS.dump_json(self._records).decode()
                await self._client.write_file(posixpath.join(self._root, self.RECORD), content)
        finally:
            await self._release()

    async def place(
        self,
        path: Annotated[str, "Where the copy goes, relative to the copies folder"],
        version: Annotated[str, "Changes whenever the source's content does"],
        read: Annotated[Callable[[], Awaitable[bytes]], "Fetches the content, only called when it is needed"],
    ) -> SandboxCopyOutcome:
        target = self._target(path)
        await self._lock.reacquire()
        stamp = await self._stamp(target)
        record = self._records.get(path)
        if stamp is not None:
            if record is None or stamp != (record.size, record.modified):
                return SandboxCopyOutcome.KEPT
            if record.version == version:
                return SandboxCopyOutcome.UNCHANGED
        directory, name = posixpath.split(target)
        await self._client.upload(directory, name, await read())
        self._stamps.pop(directory, None)
        size, modified = await self._placed_stamp(target)
        self._records[path] = SandboxCopyRecord(version=version, size=size, modified=modified)
        self._changed = True
        return SandboxCopyOutcome.COPIED if stamp is None else SandboxCopyOutcome.UPDATED

    async def _release(self) -> None:
        try:
            await self._lock.release()
        except LockNotOwnedError:
            logger.warning("The lock on %s expired while files were copied there", self._root)

    def _target(self, path: str) -> str:
        """The path relative to the home. A source's path is not ours to trust: one with `..` would leave the folder
        the mirror skips and could replace the user's own files."""
        target = SandboxHomePath.shown(path, self._root)
        if not target.startswith(f"{self._root}/"):
            raise OpenTerminalError(f"{path} lies outside the folder for copies.")
        return target

    async def _placed_stamp(self, target: str) -> _Stamp:
        stamp = await self._stamp(target)
        if stamp is None:
            raise OpenTerminalError(f"{target} is missing right after it was copied.", HTTPStatus.BAD_GATEWAY)
        return stamp

    async def _stamp(self, target: str) -> _Stamp | None:
        directory, name = posixpath.split(target)
        if directory not in self._stamps:
            self._stamps[directory] = await self._list(directory)
        return self._stamps[directory].get(name)

    async def _list(self, directory: str) -> dict[str, _Stamp]:
        try:
            listing = await self._client.list_files(directory)
        except OpenTerminalError as error:
            if error.status_code == HTTPStatus.NOT_FOUND:
                return {}
            raise
        return {entry["name"]: (entry["size"], entry["modified"]) for entry in listing["entries"]}

    async def _load(self) -> dict[str, SandboxCopyRecord]:
        try:
            content, _ = await self._client.view(posixpath.join(self._root, self.RECORD))
        except OpenTerminalError as error:
            if error.status_code == HTTPStatus.NOT_FOUND:
                return {}
            raise
        try:
            return _RECORDS.validate_json(content)
        except ValidationError:
            # Code in the sandbox can damage the file. Without a record the copies are kept as if edited, which loses
            # nothing, while failing would end copying in this conversation for good.
            logger.warning("The record of copies in %s cannot be read, so it is started again", self._root)
            return {}
