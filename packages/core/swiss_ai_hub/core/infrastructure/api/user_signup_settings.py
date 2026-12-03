from typing import Annotated

from pydantic import Field, computed_field

from swiss_ai_hub.core.settings.environment_settings import EnvironmentSettings


class UserSignupSettings(EnvironmentSettings):
    """
    Configuration for user signup role assignment.

    These settings control which roles are automatically assigned to users
    when they first authenticate with the platform. A tenant created from #1708 on stores the roles its later
    members receive, so changing NEW_TENANT_LATER_MEMBER_ROLES never changes an existing tenant; tenants that stored
    none follow REGULAR_USER_ROLES.
    """

    model_config = EnvironmentSettings.create_settings_config("AIHUB_USER_SIGNUP_")

    REGULAR_USER_ROLES: Annotated[
        str,
        Field(
            description=(
                "Comma-separated list of roles assigned to every later member (not the first) of a tenant that "
                "stores no roles of its own for later members: every tenant created before "
                "AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES existed or while default roles were off or that "
                "variable was empty, and any tenant without metadata. See the default roles page."
            ),
        ),
    ] = "AIHubUser"

    FIRST_ADMIN_USER_ROLES: Annotated[
        str,
        Field(
            description=(
                "Comma-separated list of roles assigned to the very first user. "
                "This user is typically the initial platform administrator."
            ),
        ),
    ] = "AIHubAdmin,AIHubUser"  # aihub.admin.> and aihub.user.> are separate hierarchies

    NEW_TENANT_LATER_MEMBER_ROLES: Annotated[
        str,
        Field(
            description=(
                "Comma-separated list of roles a tenant stores for its later members (not the first) when it is "
                "created. Read only at creation and only while AIHUB_CREATE_DEFAULT_ROLES is on; changing it leaves "
                "existing tenants as they are. Empty leaves new tenants on AIHUB_USER_SIGNUP_REGULAR_USER_ROLES."
            ),
        ),
    ] = "AIHubTenantUser"

    @computed_field
    @property
    def regular_user_roles_list(self) -> list[str]:
        """Returns the regular user signup roles as a list."""
        return [r.strip() for r in self.REGULAR_USER_ROLES.split(",") if r.strip()]

    @computed_field
    @property
    def first_admin_user_roles_list(self) -> list[str]:
        """Returns the first admin user signup roles as a list."""
        return [r.strip() for r in self.FIRST_ADMIN_USER_ROLES.split(",") if r.strip()]

    @computed_field
    @property
    def new_tenant_later_member_roles_list(self) -> list[str]:
        """Returns the roles a newly created tenant stores for its later members as a list."""
        return [r.strip() for r in self.NEW_TENANT_LATER_MEMBER_ROLES.split(",") if r.strip()]

    def later_member_roles_for(self, stored_later_member_roles: list[str] | None) -> list[str]:
        """A tenant's own later-member roles win; tenants created before they existed use REGULAR_USER_ROLES."""
        if stored_later_member_roles is not None:
            return list(stored_later_member_roles)
        return self.regular_user_roles_list

    def later_member_roles_for_new_tenant(self, create_default_roles: bool) -> list[str] | None:
        """Roles a tenant created now stores for its later members; None leaves them on REGULAR_USER_ROLES.

        Nothing is stored while default roles are off: a new tenant would then hold none of the configured names.
        """
        if not create_default_roles:
            return None
        return self.new_tenant_later_member_roles_list or None
