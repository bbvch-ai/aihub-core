from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator
from swiss_ai_hub.core.auth import AccessChecker

MAX_PERMISSION_TEMPLATES = 100


class MyAccessLevelsRequest(BaseModel):
    """The permission templates one page needs resolved against the caller's own access, sent in a single call."""

    permission_templates: Annotated[
        list[Annotated[str, StringConstraints(max_length=255)]],
        Field(
            min_length=1,
            max_length=MAX_PERMISSION_TEMPLATES,
            description="Permission templates to resolve, each naming concrete resources or ending in the `?*`/`?>` "
            "existence wildcards. Fill in every placeholder such as `{bucket_id}` before sending.",
            examples=[["aihub.user.service.knowledge", "aihub.user.knowledge.my-database.?>"]],
        ),
    ]

    @field_validator("permission_templates")
    @classmethod
    def validate_permission_templates(cls, permission_templates: list[str]) -> list[str]:
        """Refuses the request rather than answering ``none`` for a malformed template, which would hide the bug
        in the caller behind what looks like a missing grant."""
        for permission_template in permission_templates:
            AccessChecker.validate_permission_template(permission_template)
        return permission_templates
