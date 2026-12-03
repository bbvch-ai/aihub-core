from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.api.routes.access.dto.access_matrix_resource_type import AccessMatrixResourceType
from swiss_ai_hub.api.routes.access.dto.access_matrix_row import AccessMatrixRow
from swiss_ai_hub.api.routes.access.dto.access_matrix_tenant import AccessMatrixTenant


class AccessMatrixResponse(BaseModel):
    """The selected active tenants' effective access to every resource of the deployment."""

    tenants: Annotated[
        list[AccessMatrixTenant],
        Field(
            description="The evaluated tenants, sorted by name: those requested that are active, or the first "
            "`max_tenants` active tenants when none were requested."
        ),
    ]
    rows: Annotated[
        list[AccessMatrixRow],
        Field(
            description="Service sections in label order; each row is followed by its whole subtree, siblings "
            "sorted by label."
        ),
    ]
    unavailable_types: Annotated[
        list[AccessMatrixResourceType],
        Field(description="Resource types that could not be enumerated, so their rows are missing."),
    ] = []
    max_tenants: Annotated[int, Field(description="The most tenants one request may name in `tenant_ids`.")]
