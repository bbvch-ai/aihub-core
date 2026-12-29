"""Copies of stored files follow their source until someone edits them, and never leave their own folder."""

import json
import posixpath
from typing import Any

import pytest

from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_error import OpenTerminalError
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copies import SandboxCopies
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copy_outcome import SandboxCopyOutcome

pytestmark = pytest.mark.unit

THREAD = "65f1c0ffee00000000000001"
FOLDER = f"conversations/{THREAD}/copies"
SALES = "knowledge/finance/reports/2026/sales.xlsx"


class FakeSandbox:
    """A sandbox home in memory, with the answers open-terminal gives; every write gets a later modification time."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, float]] = {}
        self.uploads: list[str] = []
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

    async def list_files(self, directory: str) -> dict[str, Any]:
        entries = [
            {"name": posixpath.basename(path), "type": "file", "size": len(content), "modified": modified}
            for path, (content, modified) in self.files.items()
            if posixpath.dirname(path) == directory
        ]
        if not entries:
            raise OpenTerminalError("404: Directory not found", 404)
        return {"entries": entries}


async def _place(sandbox: FakeSandbox, content: bytes, version: str, path: str = SALES) -> SandboxCopyOutcome:
    async def read() -> bytes:
        return content

    async with SandboxCopies(sandbox, THREAD) as copies:
        return await copies.place(path, version, read)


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

    with pytest.raises(ConnectionError):
        async with SandboxCopies(sandbox, THREAD) as copies:
            await copies.place(SALES, "v1", read)
            await copies.place("knowledge/finance/reports/other.xlsx", "v1", fail)

    assert await _place(sandbox, b"rows", "v1") == SandboxCopyOutcome.UNCHANGED


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["../sales.xlsx", "knowledge/../../sales.xlsx", "knowledge/.hidden/a.txt", "/etc/x"])
async def test_a_path_out_of_the_folder_or_to_a_hidden_file_is_refused(path: str) -> None:
    sandbox = FakeSandbox()

    with pytest.raises(OpenTerminalError):
        await _place(sandbox, b"rows", "v1", path)

    assert sandbox.files == {}
