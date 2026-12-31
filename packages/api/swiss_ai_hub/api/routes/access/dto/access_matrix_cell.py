from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.api.routes.access.dto.access_matrix_level import AccessMatrixLevel


class AccessMatrixCell(BaseModel):
    """One subject's access to one resource."""

    level: Annotated[AccessMatrixLevel, Field(description="Effective level, after the service gates.")]
    rule_level: Annotated[
        AccessMatrixLevel, Field(description="What the rules grant, capped at the row's maximum, before the gates.")
    ]
    closed_gates: Annotated[
        list[str], Field(description="Service names whose closed gate lowered `level` below `rule_level`.")
    ] = []
