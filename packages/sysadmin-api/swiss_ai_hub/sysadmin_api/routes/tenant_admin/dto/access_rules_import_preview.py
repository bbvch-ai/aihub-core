from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record import AccessRulesRecord


class AccessRulesImportPreview(BaseModel):
    """An access rules file compared with a tenant, computed without writing anything.

    Ordered for the dialog: the tenant-level rules first, then new roles, roles that differ, roles that match the
    file, and the tenant's roles the file does not name.
    """

    source_tenant_name: Annotated[
        str | None, Field(description="The tenant the file was exported from; None when the file does not say.")
    ] = None
    records: Annotated[list[AccessRulesRecord], Field(description="The tenant-level rules and every role.")] = []
    fingerprint: Annotated[
        str, Field(description="Identifies the stored rules and roles this preview was computed from.")
    ] = ""
