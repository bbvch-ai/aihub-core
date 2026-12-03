import logging
from typing import Annotated, Self

from fastapi import Body, Depends, HTTPException, Query, Security, status
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.routes import TenantScopedController

from swiss_ai_hub.api.i18n.api_locale_string import ApiLocaleString
from swiss_ai_hub.api.i18n.dependencies.use_locale import use_locale
from swiss_ai_hub.api.routes.access.access_capability_service import AccessCapabilityService
from swiss_ai_hub.api.routes.access.access_matrix_service import MAX_MATRIX_TENANTS, AccessMatrixService
from swiss_ai_hub.api.routes.access.access_preset_service import AccessPresetService
from swiss_ai_hub.api.routes.access.default_tenant_access_rules_service import DefaultTenantAccessRulesService
from swiss_ai_hub.api.routes.access.dto.access_capabilities_dto import AccessCapabilitiesResponse
from swiss_ai_hub.api.routes.access.dto.access_capabilities_request import AccessCapabilitiesRequest
from swiss_ai_hub.api.routes.access.dto.access_matrix_response import AccessMatrixResponse
from swiss_ai_hub.api.routes.access.dto.access_preset_dto import AccessPresetDTO
from swiss_ai_hub.api.routes.access.model_roster_unavailable_error import ModelRosterUnavailableError

logger = logging.getLogger(__name__)


class AccessController(TenantScopedController):
    """Serves the access-capability catalog and preset library used by the role / tenant-ceiling editors.

    The catalog is built **locally** from the controllers this runner actually serves. A curated plane
    (sysadmin-api) that mounts only a subset of the platform overrides these endpoints to proxy them to
    the main platform API instead — see ``SysadminAccessController``.
    """

    name = ApiLocaleString.from_i18n_path("api.controllers.access.name")
    description = ApiLocaleString.from_i18n_path("api.controllers.access.description")
    icon = "mage:key"

    def __init__(
        self, *, auth: AuthHandler, route: str = "/access", additionally_required_permission: str | None = None
    ):
        super().__init__(auth=auth, route=route, additionally_required_permission=additionally_required_permission)

    def get_access_capabilities(self, route: str = "/capabilities") -> Self:
        @self.router.post(
            route,
            summary="Evaluate Access Capabilities",
            description="Returns the catalog of concrete capabilities (per service, agent and process), each with "
            "its exact access rule and whether the supplied draft rules grant it.",
            tags=self.tags,
        )
        async def get_access_capabilities(
            request: Annotated[AccessCapabilitiesRequest, Body()],
            user: Annotated[
                UserIdentity, Security(self.user_with_permission(f"aihub.admin.service.{self.service_name}"))
            ],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> AccessCapabilitiesResponse:
            # This endpoint only *reads* the capability catalog; it never grants access. But `is_sys_admin`
            # and `restrict_to_tenant` arrive in the request body, and trusting them would let a non-sysadmin
            # role admin reveal a sysadmin-level "granted" view or drop the tenant ceiling to enumerate every
            # agent, process and knowledge namespace platform-wide. Both require the *acting* user to actually
            # be a sysadmin; everyone else is forced to a ceiling-bounded, non-sysadmin view.
            acting_is_sys_admin = user.is_sys_admin
            subject = AccessChecker(
                user_access_rules=request.access_rules,
                tenant_access_rules=request.access_rules,
                is_sys_admin=request.is_sys_admin and acting_is_sys_admin,
            )
            ceiling = None
            if request.restrict_to_tenant or not acting_is_sys_admin:
                tenant_rules = user.acting_within_tenant.access_rules
                ceiling = AccessChecker(user_access_rules=tenant_rules, tenant_access_rules=tenant_rules)
            return await AccessCapabilityService.build_capabilities(subject, self._runner, t, ceiling)

        return self

    def get_access_presets(self, route: str = "/presets") -> Self:
        @self.router.get(
            route,
            summary="List Access Presets",
            description="Returns a curated, described library of common access rules for one-click authoring.",
            tags=self.tags,
        )
        async def get_access_presets(
            _: Annotated[UserIdentity, Security(self.user_with_permission(f"aihub.admin.service.{self.service_name}"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[AccessPresetDTO]:
            return AccessPresetService.get_presets(t)

        return self

    def get_default_tenant_rules(self, route: str = "/default-tenant-rules") -> Self:
        @self.router.get(
            route,
            summary="Derive Default Tenant Access Rules",
            description="Returns the access ceiling a newly created tenant should start with, derived from the "
            "models this instance actually serves minus the configured exclusions.",
            tags=self.tags,
        )
        async def get_default_tenant_rules(
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> list[str]:
            # Sysadmin-only, unlike its neighbours on this controller: the derived ceiling enumerates every
            # model this instance serves, unfiltered by the caller's own tenant. The per-service admin gate
            # those endpoints use is held by every tenant admin, which would let one tenant enumerate models
            # granted only to another. ``get_access_capabilities`` bounds that by forcing a non-sysadmin to a
            # ceiling-filtered view; there is no equivalent bound here, and none is needed — the only caller
            # is the sysadmin plane's ``PlatformAccessProxy``, forwarding a sysadmin's own token.
            try:
                return await DefaultTenantAccessRulesService.derive()
            except ModelRosterUnavailableError as roster_error:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(roster_error)
                ) from roster_error

        return self

    def get_tenant_access_matrix(self, route: str = "/tenant-matrix") -> Self:
        @self.router.get(
            route,
            summary="Tenant Access Matrix",
            description="Returns the selected active tenants' effective access level (none, user or admin) to "
            "every service, agent, process, knowledge database and model of this instance.",
            tags=self.tags,
        )
        async def get_tenant_access_matrix(
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
            tenant_ids: Annotated[
                list[str] | None,
                Query(
                    max_length=MAX_MATRIX_TENANTS,
                    description="Tenants to evaluate; ids of no active tenant are ignored. Omitted: the first "
                    f"{MAX_MATRIX_TENANTS} active tenants by name.",
                ),
            ] = None,
        ) -> AccessMatrixResponse:
            # Sysadmin-only: the matrix exposes every tenant's rules and every resource across tenants, and the
            # per-service admin gate its neighbours use is held by every tenant admin.
            return await AccessMatrixService.build_tenant_matrix(self._runner, t, tenant_ids)

        return self
