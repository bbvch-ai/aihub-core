"""A request's longest wait covers its timeout, whoever builds the request."""

import pytest
from pydantic import ValidationError

from swiss_ai_hub.core.events.agent import AgentInTheLoop, StartEvent


def _invoke(timeout_seconds: float | None, max_timeout_seconds: float | None):
    return AgentInTheLoop.invoke(
        agent_class="RAGAgent",
        agent_id="rag",
        start_event=StartEvent(),
        timeout_seconds=timeout_seconds,
        max_timeout_seconds=max_timeout_seconds,
    )


@pytest.mark.parametrize(("timeout_seconds", "max_timeout_seconds"), [(180, 60), (None, 600)])
def test_a_maximum_that_does_not_cover_the_timeout_is_refused(timeout_seconds, max_timeout_seconds):
    with pytest.raises(ValidationError, match="max_timeout_seconds"):
        _invoke(timeout_seconds, max_timeout_seconds)


@pytest.mark.parametrize(
    ("timeout_seconds", "max_timeout_seconds"), [(180, 180), (180, 600), (180, None), (None, None)]
)
def test_a_maximum_that_covers_the_timeout_is_kept(timeout_seconds, max_timeout_seconds):
    request = _invoke(timeout_seconds, max_timeout_seconds)

    assert (request.timeout_seconds, request.max_timeout_seconds) == (timeout_seconds, max_timeout_seconds)
