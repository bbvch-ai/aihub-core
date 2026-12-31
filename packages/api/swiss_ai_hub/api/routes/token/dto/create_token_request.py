from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, Field, field_validator
from pydantic.types import StringConstraints
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker


class CreateTokenRequest(BaseModel):
    name: Annotated[
        str,
        StringConstraints(min_length=1, max_length=100, strip_whitespace=True),
        Field(example="My API Token", description="Token name between 1 and 100 characters"),
    ]
    expiry_date: Annotated[
        datetime, Field(description="Expiry date in ISO format (must be in the future)", example="2025-12-31T23:59:59Z")
    ]
    scope: Annotated[
        list[str],
        Field(
            min_length=1,
            description="Access rules the token is limited to, written like a role's rules. A request is allowed "
            "only where the owner's roles, the tenant and this scope all allow it. Include the service rule of every "
            "API the token calls, such as aihub.user.service.agent. Defaults to full access, aihub.admin.>.",
            examples=[["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]],
        ),
    ] = [AccessChecker.FULL_ACCESS_RULE]

    @field_validator("expiry_date")
    @classmethod
    def expiry_date_must_be_future(cls, v: datetime) -> datetime:
        if v.tzinfo is None:  # If datetime is naive, assume UTC
            v = v.replace(tzinfo=UTC)

        if v <= datetime.now(UTC):
            raise ValueError("Expiry date must be in the future")
        return v

    @field_validator("scope")
    @classmethod
    def validate_scope(cls, value: list[str]) -> list[str]:
        for rule in value:
            if not AccessChecker.validate_user_access_rule(rule):
                raise ValueError(f"Invalid access rule: {rule!r}")
        return value

    model_config = {
        "json_schema_extra": {
            "example": {
                "name": "HR bot script",
                "expiry_date": "2027-12-31T23:59:59Z",
                "scope": ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"],
            }
        }
    }
