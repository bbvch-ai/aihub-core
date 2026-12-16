"""Taking a value out of a context, or changing it, happens in one step, so concurrent readers and writers never lose
one another's value."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.exceptions import WatchError

from swiss_ai_hub.core.context.base_context import UPDATE_ATTEMPTS, BaseContext


@pytest.mark.asyncio
async def test_pop_reads_and_removes_the_value_in_one_command():
    redis = AsyncMock()
    redis.getdel.return_value = b'{"name": "run_command"}'

    value = await BaseContext(redis, "run_context_t_r").pop("pending")

    assert value == {"name": "run_command"}
    redis.getdel.assert_awaited_once_with("run_context_t_r:pending")


@pytest.mark.asyncio
async def test_pop_of_a_missing_key_returns_the_default():
    redis = AsyncMock()
    redis.getdel.return_value = None

    assert await BaseContext(redis, "run_context_t_r").pop("pending", "nothing") == "nothing"


class _Pipeline:
    """A transaction whose first writes fail as if another writer had changed the key after it was read."""

    def __init__(self, stored: list[bytes | None], conflicts: int) -> None:
        self.stored, self.conflicts, self.written = stored, conflicts, None

    async def __aenter__(self) -> "_Pipeline":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def watch(self, key: str) -> None:
        self.key = key

    async def get(self, key: str) -> bytes | None:
        return self.stored.pop(0)

    def multi(self) -> None:
        return None

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.written = (key, value)

    async def execute(self) -> None:
        if self.conflicts:
            self.conflicts -= 1
            raise WatchError("changed")


@pytest.mark.asyncio
async def test_an_update_starts_over_on_the_value_another_writer_stored_in_between():
    pipeline = _Pipeline([b'["a"]', b'["b", "a"]'], conflicts=1)
    redis = MagicMock()
    redis.pipeline.return_value = pipeline

    value = await BaseContext(redis, "thread_t").update("tables", lambda stored: ["c", *stored], [])

    assert value == ["c", "b", "a"]
    assert pipeline.written == ("thread_t:tables", '["c", "b", "a"]')


@pytest.mark.asyncio
async def test_an_update_of_a_missing_key_changes_the_default():
    redis = MagicMock()
    redis.pipeline.return_value = _Pipeline([None], conflicts=0)

    assert await BaseContext(redis, "thread_t").update("tables", lambda stored: ["c", *stored], []) == ["c"]


@pytest.mark.asyncio
async def test_an_update_that_keeps_conflicting_raises_instead_of_retrying_without_end():
    redis = MagicMock()
    redis.pipeline.return_value = _Pipeline([b"[]"] * UPDATE_ATTEMPTS, conflicts=UPDATE_ATTEMPTS)

    with pytest.raises(WatchError):
        await BaseContext(redis, "thread_t").update("tables", lambda stored: stored, [])
