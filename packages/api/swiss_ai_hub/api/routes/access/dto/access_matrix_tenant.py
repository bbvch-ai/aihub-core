from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.persistence import TenantMetadataEntity


class AccessMatrixTenant(BaseModel):
    """A column of the access matrix."""

    id: Annotated[str, Field(description="Tenant id (slug), the key of each row's cells.")]
    name: Annotated[str, Field(description="Tenant display name.")]

    @classmethod
    def from_entity(cls, entity: TenantMetadataEntity) -> Self:
        return cls(id=entity.id, name=entity.name)
