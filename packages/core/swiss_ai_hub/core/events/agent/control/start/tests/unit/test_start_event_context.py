import json
from datetime import UTC, datetime
from typing import Annotated
from unittest.mock import MagicMock

import pytest
from pydantic import Field

from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent.control.start.start_event import StartEvent
from swiss_ai_hub.core.events.api_payload_context import ApiPayloadContext


class _StartEventWithRichTypes(StartEvent):
    """A start event whose fields JSON cannot represent natively.

    Declared here rather than reusing a production event so the guard keeps working as the real events
    change — it protects the mechanism, not one event's current field list.
    """

    occurrence: Annotated[datetime, Field(description="A timezone-aware instant.")]
    ratio: Annotated[float, Field(description="A plain float, to confirm ordinary types are untouched.")] = 0.5


class TestToContextDict:
    """`RunContext.set` serializes with `json.dumps` and `get` reads back with `json.loads`, so a
    context dict that is not JSON-serializable kills the run before any step executes — and does it
    inside the store, far from the event that caused it."""

    def test_rich_types_are_serializable(self):
        event = _StartEventWithRichTypes(occurrence=datetime(2026, 8, 18, 9, 10, tzinfo=UTC))

        json.dumps(event.to_context_dict())

    def test_values_match_what_the_store_reads_back(self):
        """Dumping in JSON mode is what makes the write and read halves agree on types."""
        event = _StartEventWithRichTypes(occurrence=datetime(2026, 8, 18, 9, 10, tzinfo=UTC))

        context = event.to_context_dict()
        assert json.loads(json.dumps(context)) == context

    def test_framework_fields_are_excluded(self):
        event = _StartEventWithRichTypes(occurrence=datetime(2026, 8, 18, 9, 10, tzinfo=UTC))

        context = event.to_context_dict()
        assert "event_id" not in context
        assert "created_at" not in context
        assert context["ratio"] == 0.5

    def test_the_users_token_scope_reaches_the_run(self):
        """The dispatcher builds every step's access checker from this, so the scope of the token that started the
        run limits each of them (#2653)."""
        scope = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]
        user = UserIdentity(id="u-1", name="Alice", email="alice@example.com", roles=[], token_scope=scope)
        event = _StartEventWithRichTypes(occurrence=datetime(2026, 8, 18, 9, 10, tzinfo=UTC), user=user)

        context = json.loads(json.dumps(event.to_context_dict()))

        assert UserIdentity.model_validate(context["user"]).token_scope == scope


class TestTokenScopeFromTheApi:
    """The API fills in the user of every start it sends, so the scope a run is held to is the caller's token's."""

    SCOPE = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]

    @pytest.mark.asyncio
    async def test_a_caller_cannot_replace_the_scope_its_token_carries(self):
        caller = UserIdentity(id="u-1", name="Alice", email="alice@example.com", roles=[], token_scope=self.SCOPE)
        forged = caller.model_copy(update={"token_scope": None}).model_dump(mode="json")
        context = ApiPayloadContext(
            user=caller, locale="en", agent_class="RAGAgent", agent_id="hr-bot", s3_client=MagicMock()
        )

        event = await StartEvent.from_api_payload(
            {"user": forged}, event_name="StartEvent", event_parents=["StartEvent"], context=context
        )

        assert json.loads(event.model_dump_json())["user"]["token_scope"] == self.SCOPE
