from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.auth import AccessChecker

from swiss_ai_hub.api.routes.access.dto.access_matrix_level import AccessMatrixLevel


class MyAccessLevelsResponse(BaseModel):
    """The caller's access level for each requested permission template."""

    levels: Annotated[
        dict[str, AccessMatrixLevel],
        Field(
            description="Access level per permission template, keyed by the template as sent, so a template sent "
            "twice is answered once. An `aihub.admin.` template resolves to `admin` or `none`, never `user`.",
            examples=[{"aihub.user.service.knowledge": "user", "aihub.user.knowledge.my-database.?>": "admin"}],
        ),
    ]

    @classmethod
    def from_access_checker(cls, access_checker: AccessChecker, permission_templates: list[str]) -> Self:
        """Spells each level as `AccessMatrixLevel`, because `AccessLevel` is an int enum and would reach the SDK
        as bare numbers."""
        return cls(
            levels={
                permission_template: AccessMatrixLevel.from_access_level(
                    access_checker.access_level(permission_template)
                )
                for permission_template in permission_templates
            }
        )
