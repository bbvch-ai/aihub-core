from typing import Annotated, Self

import yaml
from pydantic import BaseModel, Field
from swiss_ai_hub.core.persistence import RoleEntity, TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_role import AccessRulesFileRole


class AccessRulesFile(BaseModel):
    """A tenant's access rules and roles, in the YAML shape admins read and edit by hand."""

    tenant_name: Annotated[
        str | None, Field(description="The tenant the file was exported from, shown to the admin importing it.")
    ] = None
    tenant_rules: Annotated[
        list[str] | None,
        Field(description="The rules granted to the tenant as a whole; None when the file has no such section."),
    ] = None
    roles: Annotated[list[AccessRulesFileRole], Field(description="The tenant's roles with their rules.")] = []

    @classmethod
    def from_tenant(cls, tenant: TenantMetadataEntity, roles: list[RoleEntity]) -> Self:
        return cls(
            tenant_name=tenant.name,
            tenant_rules=list(tenant.access_rules),
            roles=[
                AccessRulesFileRole(name=role.name, description=role.description, rules=list(role.access_rules))
                for role in roles
            ],
        )

    def to_yaml(self) -> str:
        header = (
            f"# Access rules of tenant '{self.tenant_name}', exported from Swiss AI Hub.\n"
            "# Edit freely, then import it into a tenant from the tenant's overview page.\n"
        )
        body = yaml.safe_dump(self.model_dump(), sort_keys=False, allow_unicode=True, default_flow_style=False)
        return header + body
