from typing import Annotated, Self

from pydantic import BaseModel, Field

from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity


class ScheduleActor(BaseModel):
    """The person who created or last changed a schedule, kept with a display name so the page needs no lookup."""

    user_id: Annotated[str, Field(description="The user's id.")]
    display_name: Annotated[str, Field(description="The user's name when they made the change.")]

    @classmethod
    def from_user(cls, user: UserIdentity) -> Self:
        return cls(user_id=user.id, display_name=user.name)
