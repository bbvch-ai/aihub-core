import pytest
from pydantic import ValidationError

from swiss_ai_hub.api.routes.role.dto.usage_limit_dto import UsageLimitDTO

_PATTERN = "aihub.user.agent.>"


class TestUsageLimitBound:
    """The limit is stored as a 64-bit integer, so a value past it failed the save with a 500 instead of a 422."""

    def test_accepts_the_maximum(self) -> None:
        assert UsageLimitDTO(pattern=_PATTERN, limit=1_000_000_000, period="1d").limit == 1_000_000_000

    @pytest.mark.parametrize("limit", [1_000_000_001, 2**63])
    def test_rejects_a_limit_past_the_maximum(self, limit: int) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1000000000"):
            UsageLimitDTO(pattern=_PATTERN, limit=limit, period="1d")
