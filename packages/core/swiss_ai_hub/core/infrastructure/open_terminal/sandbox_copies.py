import logging
import posixpath
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Annotated, Self

from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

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
        self._lock = redis.lock(f"sandbox-copies:{client.openwebui_user_id}:{thread_id}", timeout=_LOCK_SECONDS)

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
        source: Annotated[str, "What the copy is made from; a path holding a copy of another source is left alone"],
        version: Annotated[str, "Changes whenever the source's content does"],
        size: Annotated[int, "The size of the source's content"],
        read: Annotated[Callable[[], Awaitable[bytes]], "Fetches the content, only called when it is needed"],
    ) -> SandboxCopyOutcome:
        target = self._target(path)
        await self._lock.reacquire()
        stamp = await self._stamp(target)
        record = self._records.get(path)
        if stamp is not None:
            if record is not None and record.source != source:
                return SandboxCopyOutcome.TAKEN
            if record is None or stamp != (record.size, record.modified):
                if stamp[0] != size or not await self._holds(target, await read()):
                    return SandboxCopyOutcome.KEPT
                self._record(path, source, version, stamp)
                return SandboxCopyOutcome.UNCHANGED
            if record.version == version:
                return SandboxCopyOutcome.UNCHANGED
        return await self._write(path, source, version, size, stamp, read)

    async def _write(
        self,
        path: str,
        source: str,
        version: str,
        size: int,
        stamp: Annotated[_Stamp | None, "The copy this one replaces, if there is one"],
        read: Callable[[], Awaitable[bytes]],
    ) -> SandboxCopyOutcome:
        target = self._target(path)
        replaced = 0 if stamp is None else stamp[0]
        if size - replaced > (await self._client.disk_space()).room_for_copies:
            return SandboxCopyOutcome.NO_ROOM
        content = await read()
        if await self._edited_since(target, stamp):
            return SandboxCopyOutcome.KEPT
        await self._upload(target, content, stamp)
        self._record(path, source, version, await self._placed_stamp(target))
        return SandboxCopyOutcome.COPIED if stamp is None else SandboxCopyOutcome.UPDATED

    async def _upload(self, target: str, content: bytes, stamp: _Stamp | None) -> None:
        directory, name = posixpath.split(target)
        self._stamps.pop(directory, None)
        try:
            await self._client.upload(directory, name, content)
        except OpenTerminalError as error:
            if error.status_code <= HTTPStatus.INTERNAL_SERVER_ERROR:
                await self._remove_cut_off(target, stamp)
            raise

    async def _remove_cut_off(self, target: str, stamp: _Stamp | None) -> None:
        """A write that ran out of space leaves the part that fitted, which takes up space and would pass for a copy
        someone edited. Failing to remove it must not hide why the write failed."""
        try:
            if await self._stamp(target) not in (None, stamp):
                await self._client.delete(target)
        except OpenTerminalError:
            logger.warning("Could not remove %s, which may be written only in part", target, exc_info=True)
        self._stamps.pop(posixpath.dirname(target), None)

    async def _edited_since(self, target: str, stamp: _Stamp | None) -> bool:
        """Fetching a large file takes long enough for someone to edit the copy meanwhile."""
        if stamp is None:
            return False
        self._stamps.pop(posixpath.dirname(target), None)
        return await self._stamp(target) not in (None, stamp)

    def _record(self, path: str, source: str, version: str, stamp: _Stamp) -> None:
        size, modified = stamp
        self._records[path] = SandboxCopyRecord(source=source, version=version, size=size, modified=modified)
        self._changed = True

    async def _holds(self, target: str, content: bytes) -> bool:
        """Whether a file the record does not account for is the source's own content all the same: a call that broke
        off after placing it could not record it, and taking it for edited would keep it from ever being replaced."""
        placed, _ = await self._client.view(target)
        return placed == content

    async def _release(self) -> None:
        """The copies are placed and recorded by now, so a lock that expired or cannot be reached fails nothing."""
        try:
            await self._lock.release()
        except RedisError:
            logger.warning("Could not release the lock on %s, which expires on its own", self._root, exc_info=True)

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
            raise OpenTerminalError(f"{target} was not saved under that name.")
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
            # Code in the sandbox can damage the file. Starting again loses nothing, since a copy without a record is
            # compared with its source, while failing would end copying in this conversation for good.
            logger.warning("The record of copies in %s cannot be read, so it is started again", self._root)
            return {}
