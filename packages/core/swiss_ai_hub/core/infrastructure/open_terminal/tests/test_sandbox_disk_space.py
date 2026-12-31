"""Copies leave room on the volume all users save their files on."""

import pytest

from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_disk_space import SandboxDiskSpace

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("total", "free", "room"),
    [
        (2_000_000_000, 2_000_000_000, 1_600_000_000),
        (2_000_000_000, 400_000_000, 0),
        (2_000_000_000, 0, -400_000_000),
        (1_000_000_000_000, 5_000_000_000, 4_000_000_000),
    ],
)
def test_a_fifth_stays_free_but_never_more_than_a_gigabyte(total: int, free: int, room: int) -> None:
    assert SandboxDiskSpace(total=total, free=free).room_for_copies == room
