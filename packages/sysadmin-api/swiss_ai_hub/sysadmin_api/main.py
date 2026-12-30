# ruff: noqa: E402
# ASGI entrypoint: `swiss_ai_hub.sysadmin_api.main:app`. The fully-qualified
# module path avoids the `app.main:app` collision with packages/api (also
# installed into this image), which has its own top-level `app/` package.
from swiss_ai_hub.core.infrastructure import AihubInstrumentor

AihubInstrumentor().instrument()

from swiss_ai_hub.api import (
    AuthProviderController,
    BrandingController,
    MyAccountController,
    MyTenantController,
    RoleController,
    UserController,
)
from swiss_ai_hub.core.auth import TokenAndOauth2Handler
from swiss_ai_hub.core.infrastructure import enable_logging
from swiss_ai_hub.core.routes import HealthController

from swiss_ai_hub.sysadmin_api import (
    SysadminAccessController,
    SysadminApiRunner,
    TenantAdminController,
    TenantBrandingAdminController,
)
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_controller import OpenWebuiModController
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_internal_controller import (
    OpenWebuiModInternalController,
)

enable_logging()


runner = SysadminApiRunner(
    title="Swiss AI Hub Sysadmin API",
    description="System administration plane — multi-tenant management endpoints.",
)
auth = TokenAndOauth2Handler.from_auth_settings()

runner.mount(
    HealthController(auth=auth).get_health(),
    OpenWebuiModInternalController(auth=auth).global_configuration().archives().workers(),
    OpenWebuiModController(auth=auth)
    .get_host()
    .global_configuration()
    .catalog()
    .get_builtins()
    .install_builtin()
    .get_configuration()
    .replace_configuration()
    .inspect()
    .install(),
    TenantAdminController(auth=auth)
    .list_tenants()
    .list_unconfigured_tenants()
    .get_default_access_rules()
    # Before get_tenant(): its "/{tenant_id}" route would otherwise take "access-matrix".
    .get_tenant_access_matrix()
    .get_tenant()
    .create_tenant_metadata()
    .provision_tenant()
    .update_tenant_metadata()
    .export_access_rules()
    .preview_access_rules_import()
    .import_access_rules()
    .delete_tenant_metadata(),
    TenantBrandingAdminController(auth=auth)
    .get_tenant_branding()
    .update_tenant_branding()
    .upload_tenant_branding_image()
    .delete_tenant_branding_image(),
    # Controllers from packages/api re-mounted here so sysadmin-web's inherited
    # @swiss-ai-hub/web composables resolve same-origin against sysadmin-api,
    # letting the sysadmin plane run as a self-contained product slice (no main
    # API required). Code ownership stays in packages/api; sysadmin-api only
    # picks the surface it needs.
    #
    # MyAccountController only registers ``get_my_identity()`` — the identity-only
    # split — because ``get_my_account`` returns an access matrix enumerated from
    # ``runner.controllers``, which on sysadmin-api would be a misleadingly
    # narrow subset of the platform surface. The middleware-relevant ``is_sys_admin``
    # field lives on the identity DTO already.
    MyAccountController(auth=auth).get_my_identity(),
    # The sysadmin sees every tenant but its tenant-scoped routes (users, roles) only serve
    # tenants whose Keycloak group the sysadmin belongs to; the UI needs this list to say so.
    MyTenantController(auth=auth).get_my_tenants(),
    UserController(auth=auth).get_user().get_users().assign_role().revoke_role(),
    RoleController(auth=auth).get_role().get_roles().create_role().update_role().delete_role(),
    # The access catalog depends on the full controller surface a deployment serves, which this curated
    # plane does not have — SysadminAccessController overrides the endpoints to proxy them to the main API.
    SysadminAccessController(auth=auth).get_access_capabilities().get_access_presets(),
    AuthProviderController(auth=auth).get_auth_providers().get_auth_provider(),
    # The inherited login page shows the instance's branding, and the branding page shows uploaded images.
    BrandingController(auth=auth).get_default_branding().get_branding_image(),
)

app = runner.create_app()
