import hashlib

from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import NoticeKind, NoticeSeverity

from swiss_ai_hub.agent.context.run.run_context import RunContext


class RunNotice:
    """Shows a notice once per run, for steps a model may run many times in one answer: every tool call reading the
    same unreadable file would otherwise add the same notice again."""

    @staticmethod
    async def show_once(
        run_context: RunContext | None,
        displayer: EventDisplayer,
        kind: NoticeKind,
        message: str,
        items: list[str],
        severity: NoticeSeverity = NoticeSeverity.INFO,
        hint: str | None = None,
    ) -> None:
        if run_context is not None and not await run_context.set_if_absent(RunNotice._key(kind, items), True):
            return
        await displayer.display_notice(kind, message, items=items, severity=severity, hint=hint)

    @staticmethod
    def _key(kind: NoticeKind, items: list[str]) -> str:
        digest = hashlib.sha256("\n".join(sorted(items)).encode()).hexdigest()[:16]
        return f"notice:{kind.value}:{digest}"
