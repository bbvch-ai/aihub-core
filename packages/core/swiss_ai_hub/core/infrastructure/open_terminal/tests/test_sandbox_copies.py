"""Copies of stored files follow their source until someone edits them, and never leave their own folder."""

import asyncio
import json
import posixpath
from typing import Any

import pytest
from redis.exceptions import ConnectionError as ValkeyConnectionError
from redis.exceptions import LockNotOwnedError

from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_error import OpenTerminalError
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copies import SandboxCopies
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copy_outcome import SandboxCopyOutcome
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_disk_space import SandboxDiskSpace

pytestmark = pytest.mark.unit

THREAD = "65f1c0ffee00000000000001"
FOLDER = f"conversations/{THREAD}/copies"
SALES = "knowledge/finance/reports/2026/sales.xlsx"


class FakeSandbox:
    """A sandbox home in memory, with the answers open-terminal gives; every write gets a later modification time."""

    openwebui_user_id = "owui-1"

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, float]] = {}
        self.uploads: list[str] = []
        self.capacity = 1_000_000
        self.clock = 1000.25

    def put(self, path: str, content: bytes) -> None:
        self.clock += 1
        self.files[path] = (content, self.clock)

    async def upload(self, directory: str, filename: str, content: bytes) -> dict[str, Any]:
        path = posixpath.join(directory, filename)
        self.put(path, content)
        self.uploads.append(path)
        return {}

    async def write_file(self, path: str, content: str) -> dict[str, Any]:
        self.put(path, content.encode())
        return {}

    async def view(self, path: str) -> tuple[bytes, str]:
        if path not in self.files:
            raise OpenTerminalError("404: File not found", 404)
        return self.files[path][0], "application/json"

    async def disk_space(self) -> SandboxDiskSpace:
        used = sum(len(content) for content, _ in self.files.values())
        return SandboxDiskSpace(total=self.capacity, free=self.capacity - used)

    async def delete(self, path: str) -> dict[str, Any]:
        del self.files[path]
        return {}

    async def list_files(self, directory: str) -> dict[str, Any]:
        entries = [
            {"name": posixpath.basename(path), "type": "file", "size": len(content), "modified": modified}
            for path, (content, modified) in self.files.items()
            if posixpath.dirname(path) == directory
        ]
        if not entries:
            raise OpenTerminalError("404: Directory not found", 404)
        return {"entries": entries}


class FakeLock:
    """One caller's hold on a lock others may be waiting for; `expired` is a hold that ran out meanwhile."""

    def __init__(self, held: asyncio.Lock) -> None:
        self._held = held
        self.expired = False

    async def acquire(self, blocking_timeout: float) -> bool:
        try:
            return await asyncio.wait_for(self._held.acquire(), min(blocking_timeout, 1))
        except TimeoutError:
            return False

    async def reacquire(self) -> bool:
        if self.expired:
            raise LockNotOwnedError("expired")
        return True

    async def release(self) -> None:
        if self.expired:
            raise LockNotOwnedError("expired")
        self._held.release()


class FakeRedis:
    def __init__(self) -> None:
        self.held: dict[str, asyncio.Lock] = {}
        self.locks: list[FakeLock] = []

    def lock(self, name: str, timeout: float) -> FakeLock:
        self.locks.append(FakeLock(self.held.setdefault(name, asyncio.Lock())))
        return self.locks[-1]


async def _place(sandbox: FakeSandbox, content: bytes, version: str, path: str = SALES) -> SandboxCopyOutcome:
    async def read() -> bytes:
        return content

    async with SandboxCopies(sandbox, THREAD, FakeRedis()) as copies:
        return await copies.place(path, path, version, len(content), read)


@pytest.mark.asyncio
async def test_a_copy_lands_under_its_path_and_is_recorded_inside_the_folder() -> None:
    sandbox = FakeSandbox()

    outcome = await _place(sandbox, b"rows", "v1")

    assert outcome == SandboxCopyOutcome.COPIED
    assert sandbox.files[f"{FOLDER}/{SALES}"][0] == b"rows"
    assert json.loads(sandbox.files[f"{FOLDER}/.copies.json"][0])[SALES]["version"] == "v1"


@pytest.mark.asyncio
async def test_an_unchanged_source_is_not_copied_again() -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")

    outcome = await _place(sandbox, b"rows", "v1")

    assert outcome == SandboxCopyOutcome.UNCHANGED
    assert sandbox.uploads == [f"{FOLDER}/{SALES}"]


@pytest.mark.asyncio
async def test_a_changed_source_replaces_an_untouched_copy() -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")

    outcome = await _place(sandbox, b"new rows", "v2")

    assert outcome == SandboxCopyOutcome.UPDATED
    assert sandbox.files[f"{FOLDER}/{SALES}"][0] == b"new rows"
    assert await _place(sandbox, b"new rows", "v2") == SandboxCopyOutcome.UNCHANGED


@pytest.mark.asyncio
@pytest.mark.parametrize("version", ["v1", "v2"])
async def test_an_edited_copy_is_kept_even_with_the_same_size(version: str) -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")
    sandbox.put(f"{FOLDER}/{SALES}", b"mine")

    outcome = await _place(sandbox, b"new rows", version)

    assert outcome == SandboxCopyOutcome.KEPT
    assert sandbox.files[f"{FOLDER}/{SALES}"][0] == b"mine"


@pytest.mark.asyncio
async def test_a_file_that_was_never_copied_here_is_not_replaced() -> None:
    sandbox = FakeSandbox()
    sandbox.put(f"{FOLDER}/{SALES}", b"mine")

    assert await _place(sandbox, b"rows", "v1") == SandboxCopyOutcome.KEPT
    assert sandbox.uploads == []


@pytest.mark.asyncio
async def test_a_deleted_copy_is_placed_again() -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")
    del sandbox.files[f"{FOLDER}/{SALES}"]

    assert await _place(sandbox, b"rows", "v1") == SandboxCopyOutcome.COPIED
    assert sandbox.files[f"{FOLDER}/{SALES}"][0] == b"rows"


@pytest.mark.asyncio
async def test_copies_made_before_a_failure_are_recorded() -> None:
    sandbox = FakeSandbox()

    async def read() -> bytes:
        return b"rows"

    async def fail() -> bytes:
        raise ConnectionError("storage is down")

    async def copy_both() -> None:
        other = "knowledge/finance/reports/other.xlsx"
        async with SandboxCopies(sandbox, THREAD, FakeRedis()) as copies:
            await copies.place(SALES, SALES, "v1", 4, read)
            await copies.place(other, other, "v1", 4, fail)

    with pytest.raises(ConnectionError):
        await copy_both()

    assert await _place(sandbox, b"rows", "v1") == SandboxCopyOutcome.UNCHANGED


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["../sales.xlsx", "knowledge/../../sales.xlsx", "knowledge/.hidden/a.txt", "/etc/x"])
async def test_a_path_out_of_the_folder_or_to_a_hidden_file_is_refused(path: str) -> None:
    sandbox = FakeSandbox()

    with pytest.raises(OpenTerminalError):
        await _place(sandbox, b"rows", "v1", path)

    assert sandbox.files == {}


async def _rows() -> bytes:
    await asyncio.sleep(0)
    return b"rows"


@pytest.mark.asyncio
async def test_calls_running_side_by_side_keep_each_others_records() -> None:
    sandbox, redis = FakeSandbox(), FakeRedis()

    async def copy(path: str) -> None:
        async with SandboxCopies(sandbox, THREAD, redis) as copies:
            await copies.place(path, path, "v1", 4, _rows)

    await asyncio.gather(copy(SALES), copy("knowledge/finance/reports/other.xlsx"))

    assert set(json.loads(sandbox.files[f"{FOLDER}/.copies.json"][0])) == {
        SALES,
        "knowledge/finance/reports/other.xlsx",
    }


@pytest.mark.asyncio
async def test_a_call_that_waited_too_long_is_told_to_try_again() -> None:
    sandbox, redis = FakeSandbox(), FakeRedis()

    second = SandboxCopies(sandbox, THREAD, redis)
    async with SandboxCopies(sandbox, THREAD, redis):
        with pytest.raises(OpenTerminalError, match="still being copied"):
            await second.__aenter__()


@pytest.mark.asyncio
async def test_a_call_that_lost_its_lock_does_not_overwrite_the_record() -> None:
    sandbox, redis = FakeSandbox(), FakeRedis()
    copies = SandboxCopies(sandbox, THREAD, redis)
    await copies.__aenter__()
    await copies.place(SALES, SALES, "v1", 4, _rows)
    redis.locks[0].expired = True

    with pytest.raises(LockNotOwnedError):
        await copies.__aexit__()

    assert f"{FOLDER}/.copies.json" not in sandbox.files


@pytest.mark.asyncio
async def test_the_lock_is_free_again_after_a_record_that_could_not_be_loaded() -> None:
    sandbox, redis = FakeSandbox(), FakeRedis()

    async def fail(_: str) -> tuple[bytes, str]:
        raise OpenTerminalError("down", 502)

    sandbox.view = fail
    failing = SandboxCopies(sandbox, THREAD, redis)
    with pytest.raises(OpenTerminalError, match="down"):
        await failing.__aenter__()

    assert not any(held.locked() for held in redis.held.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("damaged", [b'{"a":', b"[]", b""])
async def test_a_damaged_record_keeps_the_copies_and_does_not_end_copying(damaged: bytes) -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")
    sandbox.put(f"{FOLDER}/.copies.json", damaged)

    assert await _place(sandbox, b"rows", "v1", "knowledge/new.xlsx") == SandboxCopyOutcome.COPIED
    assert await _place(sandbox, b"new rows", "v2") == SandboxCopyOutcome.KEPT
    assert await _place(sandbox, b"rows", "v1", "knowledge/new.xlsx") == SandboxCopyOutcome.UNCHANGED


@pytest.mark.asyncio
@pytest.mark.parametrize("version", ["v1", "v2"])
async def test_a_copy_that_could_not_be_recorded_still_follows_its_source(version: str) -> None:
    sandbox = FakeSandbox()
    if version == "v2":
        await _place(sandbox, b"old rows", "v1")
    save = sandbox.write_file

    async def fail(*_: str) -> dict[str, Any]:
        raise OpenTerminalError("down", 502)

    sandbox.write_file = fail
    with pytest.raises(OpenTerminalError, match="down"):
        await _place(sandbox, b"rows", version)
    sandbox.write_file = save

    assert await _place(sandbox, b"rows", version) == SandboxCopyOutcome.UNCHANGED
    assert await _place(sandbox, b"new rows", "v3") == SandboxCopyOutcome.UPDATED


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [LockNotOwnedError("expired"), ValkeyConnectionError("gone")])
async def test_a_lock_that_cannot_be_released_does_not_fail_the_copies(error: Exception) -> None:
    sandbox, redis = FakeSandbox(), FakeRedis()

    async def fail() -> None:
        raise error

    async with SandboxCopies(sandbox, THREAD, redis) as copies:
        redis.locks[0].release = fail
        await copies.place(SALES, SALES, "v1", 4, _rows)

    assert json.loads(sandbox.files[f"{FOLDER}/.copies.json"][0])[SALES]["version"] == "v1"


@pytest.mark.asyncio
async def test_a_file_saved_under_another_name_is_refused_without_blaming_the_sandbox() -> None:
    sandbox = FakeSandbox()
    upload = sandbox.upload

    async def rename(directory: str, _: str, content: bytes) -> dict[str, Any]:
        return await upload(directory, "share.xlsx", content)

    sandbox.upload = rename
    with pytest.raises(OpenTerminalError, match="not saved under that name") as refused:
        await _place(sandbox, b"rows", "v1", "knowledge/\\\\server\\share.xlsx")

    assert refused.value.status_code == 400


@pytest.mark.asyncio
async def test_an_edited_copy_of_another_size_is_kept_without_fetching_its_source() -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")
    sandbox.put(f"{FOLDER}/{SALES}", b"edited by code")

    async def fail() -> bytes:
        raise AssertionError("The source was fetched")

    async with SandboxCopies(sandbox, THREAD, FakeRedis()) as copies:
        assert await copies.place(SALES, SALES, "v2", 4, fail) == SandboxCopyOutcome.KEPT


@pytest.mark.asyncio
async def test_a_call_that_lost_its_lock_places_nothing_more() -> None:
    sandbox, redis = FakeSandbox(), FakeRedis()

    async def copy() -> None:
        async with SandboxCopies(sandbox, THREAD, redis) as copies:
            redis.locks[0].expired = True
            await copies.place(SALES, SALES, "v1", 4, _rows)

    with pytest.raises(LockNotOwnedError):
        await copy()

    assert sandbox.files == {}


@pytest.mark.asyncio
async def test_a_copy_of_another_source_is_left_alone_until_it_is_deleted() -> None:
    sandbox = FakeSandbox()
    path = "knowledge/a.pdf.md"

    async def place(source: str) -> SandboxCopyOutcome:
        async with SandboxCopies(sandbox, THREAD, FakeRedis()) as copies:
            return await copies.place(path, source, source, 4, _rows)

    assert await place("a.pdf") == SandboxCopyOutcome.COPIED
    assert await place("a.pdf.md") == SandboxCopyOutcome.TAKEN
    assert await place("a.pdf") == SandboxCopyOutcome.UNCHANGED
    del sandbox.files[f"{FOLDER}/{path}"]
    assert await place("a.pdf.md") == SandboxCopyOutcome.COPIED


@pytest.mark.asyncio
@pytest.mark.parametrize("edited", [True, False])
async def test_an_edit_made_while_the_source_is_fetched_is_kept(edited: bool) -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")

    async def read() -> bytes:
        if edited:
            sandbox.put(f"{FOLDER}/{SALES}", b"edited")
        else:
            del sandbox.files[f"{FOLDER}/{SALES}"]
        return b"new rows"

    async with SandboxCopies(sandbox, THREAD, FakeRedis()) as copies:
        await copies.place(SALES, SALES, "v2", 8, read)

    assert sandbox.files[f"{FOLDER}/{SALES}"][0] == (b"edited" if edited else b"new rows")


@pytest.mark.asyncio
async def test_users_sharing_a_conversation_do_not_wait_for_each_other() -> None:
    redis, other = FakeRedis(), FakeSandbox()
    other.openwebui_user_id = "owui-2"

    async with SandboxCopies(FakeSandbox(), THREAD, redis), SandboxCopies(other, THREAD, redis):
        assert len(redis.held) == 2


@pytest.mark.asyncio
async def test_a_copy_that_would_eat_into_the_reserve_is_neither_fetched_nor_placed() -> None:
    sandbox = FakeSandbox()
    sandbox.capacity = 100

    async def fail() -> bytes:
        raise AssertionError("The source was fetched")

    async with SandboxCopies(sandbox, THREAD, FakeRedis()) as copies:
        assert await copies.place(SALES, SALES, "v1", 81, fail) == SandboxCopyOutcome.NO_ROOM

    assert sandbox.files == {}
    assert await _place(sandbox, b"r" * 80, "v1") == SandboxCopyOutcome.COPIED


@pytest.mark.asyncio
async def test_a_newer_version_only_needs_room_for_what_it_adds() -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"r" * 500, "v1")
    used = sum(len(content) for content, _ in sandbox.files.values())
    sandbox.capacity = int((used + 10) / 0.8) + 1

    assert await _place(sandbox, b"r" * 520, "v2") == SandboxCopyOutcome.NO_ROOM
    assert sandbox.files[f"{FOLDER}/{SALES}"][0] == b"r" * 500
    assert await _place(sandbox, b"r" * 505, "v2") == SandboxCopyOutcome.UPDATED


@pytest.mark.asyncio
async def test_copies_already_there_are_found_on_a_full_volume() -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")
    sandbox.capacity = 0

    assert await _place(sandbox, b"rows", "v1") == SandboxCopyOutcome.UNCHANGED


@pytest.mark.asyncio
@pytest.mark.parametrize("earlier", [True, False])
async def test_a_file_cut_off_by_a_full_volume_is_removed_and_copied_the_next_time(earlier: bool) -> None:
    sandbox = FakeSandbox()
    if earlier:
        await _place(sandbox, b"rows", "v1")
    upload = sandbox.upload

    async def run_out(directory: str, filename: str, content: bytes) -> dict[str, Any]:
        await upload(directory, filename, content[:3])
        raise OpenTerminalError("400: [Errno 28] No space left on device")

    sandbox.upload = run_out
    with pytest.raises(OpenTerminalError, match="No space left"):
        await _place(sandbox, b"new rows", "v2")
    sandbox.upload = upload

    assert f"{FOLDER}/{SALES}" not in sandbox.files
    assert await _place(sandbox, b"new rows", "v2") == SandboxCopyOutcome.COPIED


@pytest.mark.asyncio
async def test_a_refused_write_that_changed_nothing_keeps_the_earlier_copy() -> None:
    sandbox = FakeSandbox()
    await _place(sandbox, b"rows", "v1")

    async def refuse(*_: object) -> dict[str, Any]:
        raise OpenTerminalError("403: Access denied", 403)

    sandbox.upload = refuse
    with pytest.raises(OpenTerminalError, match="Access denied"):
        await _place(sandbox, b"new rows", "v2")

    assert sandbox.files[f"{FOLDER}/{SALES}"][0] == b"rows"


@pytest.mark.asyncio
async def test_a_cut_off_file_that_cannot_be_removed_does_not_hide_why_the_write_failed() -> None:
    sandbox = FakeSandbox()
    upload = sandbox.upload

    async def run_out(directory: str, filename: str, content: bytes) -> dict[str, Any]:
        await upload(directory, filename, content[:3])
        raise OpenTerminalError("400: [Errno 28] No space left on device")

    async def refuse(_: str) -> dict[str, Any]:
        raise OpenTerminalError("500: no", 500)

    sandbox.upload, sandbox.delete = run_out, refuse

    with pytest.raises(OpenTerminalError, match="No space left"):
        await _place(sandbox, b"rows", "v1")
