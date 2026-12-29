from collections.abc import Iterator
from unittest.mock import AsyncMock, patch

import pytest

from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition

PROFILE_READING = (
    "swiss_ai_hub.agent.capabilities.record_extraction.profile_instruction_reading.ProfileInstructionReading.ask"
)


@pytest.fixture(autouse=True)
def profile_reading(request: pytest.FixtureRequest) -> Iterator[AsyncMock | None]:
    """Every profile has a default instruction prompt, so every request reads it: here as setting no condition, which
    a test changes through `return_value`. Tests against a live provider read it for real."""
    if request.node.get_closest_marker("external"):
        yield None
        return
    with patch(PROFILE_READING, AsyncMock(return_value=ProfileCondition())) as ask:
        yield ask
