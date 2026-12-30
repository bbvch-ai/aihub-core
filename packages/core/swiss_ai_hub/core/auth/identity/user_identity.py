from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity


class UserIdentity(BaseModel):
    """Lightweight identity object for authenticated users."""

    id: Annotated[str, Field(description="The unique identifier for the user.")]
    name: Annotated[str, Field(description="The name of the user.")]
    email: Annotated[str, Field(description="The email address of the user.")]
    roles: Annotated[list[str], Field(description="The roles assigned to the user within the acting tenant.")]
    acting_within_tenant: Annotated[
        TenantIdentity | None, Field(description="The tenant context the user is operating within.")
    ] = None
    is_sys_admin: Annotated[
        bool, Field(description="Whether the user has the AIHubSysAdmin realm role (from the JWT).")
    ] = False
    openwebui_sys_admin: Annotated[
        bool,
        Field(
            description="Whether the user has the AIHubSysAdmin realm role but arrived through OpenWebUI's signed "
            "headers. Grants user access in the acting tenant instead of the sysadmin bypass."
        ),
    ] = False
    token_scope: Annotated[
        list[str] | None,
        Field(
            description="The access rules the authenticating API token is limited to, or None when the credential "
            "is not limited. Serialized with the identity, so the agent runs a token starts, and every run they "
            "delegate to, stay within it.",
        ),
    ] = None
