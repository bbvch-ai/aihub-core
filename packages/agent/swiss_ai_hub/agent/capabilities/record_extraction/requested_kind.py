import asyncio
import re
from typing import Annotated

from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import DocumentKindCheck, LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler


class RequestedKind:
    """How the kind of document a request names relates to the one the profile's instructions limit the agent to."""

    @staticmethod
    async def is_another(
        requested: Annotated[str | None, "The kind the request names"],
        fixed: Annotated[str | None, "The kind the profile's instructions name"],
        llm_config: LLMConfig,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
    ) -> bool | None:
        """Whether no document can be of both; None when a side names no kind.

        The check a document gets decides, on the requested kind as a title: the model that reads the request called
        "leases" a conflict with "only rental agreements", and refused what the profile allows. A kind left open is no
        conflict, as every document is still held against both. One kind inside the other needs no check, but only from
        the start of a word: "lease agreements" also stand in "release agreements"."""
        if not requested or not fixed:
            return None
        inner, outer = sorted((" ".join(kind.casefold().split()) for kind in (requested, fixed)), key=len)
        if re.search(rf"(?<!\w){re.escape(inner)}", outer):
            return False
        async with llm_config.cost_reporting_llm(displayer, user=user) as llm:
            match = await DocumentKindCheck.judge([fixed], requested, f"# {requested}", llm, asyncio.Semaphore(1), t)
        return match.fails
