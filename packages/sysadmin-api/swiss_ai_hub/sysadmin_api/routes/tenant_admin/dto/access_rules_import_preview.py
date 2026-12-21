from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record import AccessRulesRecord


class AccessRulesImportPreview(BaseModel):
    """Every record of an import with its outcome for each allowed action, computed without writing anything.

    Ordered for the dialog: the tenant-level rules first, then new roles, roles that differ, and roles that already
    match the file.
    """

    records: Annotated[list[AccessRulesRecord], Field(description="The records of the file.")] = []
    fingerprint: Annotated[
        str, Field(description="Identifies the stored rules and roles this preview was computed from.")
    ] = ""
