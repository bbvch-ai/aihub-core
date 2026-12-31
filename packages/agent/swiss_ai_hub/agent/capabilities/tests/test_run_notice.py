"""A notice a model's repeated tool calls would raise again reaches the user once per run, while a notice about other
resources still shows."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from swiss_ai_hub.core.events.agent import NoticeKind, NoticeSeverity

from swiss_ai_hub.agent.context.run.run_notice import RunNotice


class _RunContext:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    async def set_if_absent(self, key: str, value: object) -> bool:
        if key in self.values:
            return False
        self.values[key] = value
        return True


async def _show(run_context, displayer, items: list[str]) -> None:
    await RunNotice.show_once(
        run_context,
        displayer,
        NoticeKind.UNREADABLE_FILES,
        "These attached files could not be read:",
        items,
        severity=NoticeSeverity.WARNING,
        hint="Paste their text.",
    )


@pytest.mark.asyncio
async def test_the_same_notice_shows_once_per_run():
    run_context, displayer = _RunContext(), MagicMock(display_notice=AsyncMock())

    await _show(run_context, displayer, ["broken.pdf"])
    await _show(run_context, displayer, ["broken.pdf"])

    displayer.display_notice.assert_awaited_once_with(
        NoticeKind.UNREADABLE_FILES,
        "These attached files could not be read:",
        items=["broken.pdf"],
        severity=NoticeSeverity.WARNING,
        hint="Paste their text.",
    )


@pytest.mark.asyncio
async def test_a_notice_about_other_resources_still_shows():
    run_context, displayer = _RunContext(), MagicMock(display_notice=AsyncMock())

    await _show(run_context, displayer, ["broken.pdf"])
    await _show(run_context, displayer, ["other.docx"])

    assert displayer.display_notice.await_count == 2


@pytest.mark.asyncio
async def test_without_a_run_context_every_notice_shows():
    displayer = MagicMock(display_notice=AsyncMock())

    await _show(None, displayer, ["broken.pdf"])
    await _show(None, displayer, ["broken.pdf"])

    assert displayer.display_notice.await_count == 2
