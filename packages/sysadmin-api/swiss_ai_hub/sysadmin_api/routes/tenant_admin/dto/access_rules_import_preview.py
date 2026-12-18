from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_mode import AccessRulesImportMode
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.role_rules_change import RoleRulesChange


class AccessRulesImportPreview(BaseModel):
    """Every change an import makes to a tenant, computed without writing anything."""

    mode: Annotated[AccessRulesImportMode, Field(description="The mode the changes were computed for.")]
    overlaps_existing: Annotated[
        bool,
        Field(description="Whether the file names rules the tenant or its roles already hold, so the mode matters."),
    ]
    tenant_rules_added: Annotated[list[str], Field(description="Tenant-level rules the tenant gains.")] = []
    tenant_rules_removed: Annotated[list[str], Field(description="Tenant-level rules the tenant loses.")] = []
    role_changes: Annotated[list[RoleRulesChange], Field(description="Roles the import creates or changes.")] = []
    untouched_roles: Annotated[list[str], Field(description="Existing roles the import leaves as they are.")] = []
