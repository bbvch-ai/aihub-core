from typing import Annotated, Self

from pydantic import Field

from swiss_ai_hub.api.routes.access.dto.access_matrix_cell import AccessMatrixCell
from swiss_ai_hub.api.routes.access.dto.access_matrix_resource import AccessMatrixResource


class AccessMatrixRow(AccessMatrixResource):
    """A resource with its evaluated cells. A subclass rather than a wrapper so the generated client type stays
    flat."""

    cells: Annotated[
        dict[str, AccessMatrixCell],
        Field(description="Keyed by subject id (tenant id). Empty for header rows and unaddressable rows."),
    ]

    @classmethod
    def from_resource(cls, resource: AccessMatrixResource, cells: dict[str, AccessMatrixCell]) -> Self:
        return cls(**resource.model_dump(), cells=cells)
