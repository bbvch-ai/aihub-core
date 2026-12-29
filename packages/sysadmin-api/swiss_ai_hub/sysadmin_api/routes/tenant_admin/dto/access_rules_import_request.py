from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record_changes import AccessRulesRecordChanges


class AccessRulesImportRequest(BaseModel):
    """An access rules file to import, with the rules the admin picked from its preview.

    Only what is picked is written: a record left out stays as it is, and a new role left out is not created.
    """

    content: Annotated[str, Field(description="The text of an exported access rules file.", max_length=1_000_000)]
    tenant_rules: Annotated[
        AccessRulesRecordChanges | None, Field(description="The picked changes to the tenant-level rules.")
    ] = None
    roles: Annotated[
        dict[str, AccessRulesRecordChanges],
        Field(description="The picked changes by role name. Naming a new role creates it with the picked rules."),
    ] = {}
    preview_fingerprint: Annotated[
        str | None,
        Field(description="The fingerprint of the preview the picks were made on; a changed tenant is rejected."),
    ] = None
