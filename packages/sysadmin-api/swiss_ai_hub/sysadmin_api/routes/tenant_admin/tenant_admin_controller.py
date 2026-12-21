import logging
from typing import Annotated, Self

from fastapi import HTTPException, Query, Request, Security, status
from mongoengine.errors import NotUniqueError
from swiss_ai_hub.api import AccessMatrixResponse
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.routes import Controller

from swiss_ai_hub.sysadmin_api.i18n import SysadminApiLocaleString
from swiss_ai_hub.sysadmin_api.routes.access.platform_access_proxy import PlatformAccessProxy
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_export_response import AccessRulesExportResponse
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_preview import AccessRulesImportPreview
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_preview_request import AccessRulesPreviewRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.create_tenant_metadata_request import CreateTenantMetadataRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.tenant_response import TenantResponse
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.update_tenant_metadata_request import UpdateTenantMetadataRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_access_rules_service import TenantAccessRulesService
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_service import TenantAdminService

logger = logging.getLogger(__name__)


class TenantAdminController(Controller):
    """System administrator endpoints for tenant metadata management.

    Not tenant-scoped — these endpoints live at ``/admin/tenants/`` and require
    the ``AIHubSysAdmin`` Keycloak realm role. Manages MongoDB metadata attached to
    existing Keycloak tenant groups. See `TenantAdminService` for the ownership split.
    """

    name = SysadminApiLocaleString.from_i18n_path("sysadmin.controllers.tenant_admin.name")
    description = SysadminApiLocaleString.from_i18n_path("sysadmin.controllers.tenant_admin.description")
    icon = "mage:building-tree"

    _TENANT_ROUTE = "/{tenant_id}"

    def __init__(self, *, auth: AuthHandler, route: str = "/admin/tenants"):
        super().__init__(auth=auth, route=route)

    def list_tenants(self, route: str = "/") -> Self:
        @self.router.get(route, tags=self.tags)
        async def list_tenants(
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> list[TenantResponse]:
            """Lists all tenants: active (Keycloak + metadata) and orphaned (metadata only)."""
            return await TenantAdminService.list_tenants()

        return self

    def list_unconfigured_tenants(self, route: str = "/unconfigured") -> Self:
        @self.router.get(route, tags=self.tags)
        async def list_unconfigured_tenants(
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> list[str]:
            """Lists Keycloak tenant group names that don't yet have metadata configured."""
            return await TenantAdminService.list_unconfigured_tenant_ids()

        return self

    def get_default_access_rules(self, route: str = "/default-access-rules") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_default_access_rules(
            http_request: Request,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> list[str]:
            """The ceiling a new tenant starts with, so the configure form can show it before saving."""
            return await self._fetch_default_access_rules(http_request)

        return self

    def get_tenant_access_matrix(self, route: str = "/access-matrix") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_tenant_access_matrix(
            http_request: Request,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
            tenant_ids: Annotated[
                list[str] | None,
                Query(
                    description="Tenants to evaluate, at most the response's `max_tenants`; ids of no active "
                    "tenant are ignored. Omitted: the first active tenants by name."
                ),
            ] = None,
        ) -> AccessMatrixResponse:
            """The selected active tenants' effective access (none, user or admin) to every resource of the
            instance."""
            return await self._fetch_tenant_access_matrix(http_request, tenant_ids)

        return self

    def get_tenant(self, route: str = _TENANT_ROUTE) -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_tenant(
            tenant_id: str,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> TenantResponse:
            """Retrieves a single tenant by its ID."""
            return await TenantAdminService.get_tenant(tenant_id)

        return self

    def create_tenant_metadata(self, route: str = "/") -> Self:
        @self.router.post(route, status_code=status.HTTP_201_CREATED, tags=self.tags)
        async def create_tenant_metadata(
            data: CreateTenantMetadataRequest,
            http_request: Request,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> TenantResponse:
            """Attaches metadata (name, description, access rules) to an existing Keycloak tenant group."""
            # Omitting the rules means "whatever this instance considers standard", which only the platform
            # API can answer. Resolving it here rather than in the service keeps the proxy hop — and the
            # Request it needs — in the HTTP layer, and still runs before any side effect, so a gateway
            # failure leaves the tenant Unconfigured and retryable rather than half-built.
            if data.access_rules is None:
                data = data.model_copy(update={"access_rules": await self._fetch_default_access_rules(http_request)})
            try:
                return await TenantAdminService.create_tenant_metadata(data)
            except NotUniqueError:
                raise HTTPException(status_code=409, detail=f"Tenant with name '{data.name}' already exists.")

        return self

    def provision_tenant(self, route: str = "/provision") -> Self:
        @self.router.post(route, tags=self.tags)
        async def provision_tenant(
            data: CreateTenantMetadataRequest,
            http_request: Request,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> TenantResponse:
            """Idempotently provision a tenant: create the Keycloak group if missing, then upsert its
            metadata. Built for an external source of truth (e.g. the LCDM Hub) to push its tenants in
            and re-run the sync repeatedly (flat — each tenant becomes its own group under /tenants/)."""
            # A new tenant gets the same standard ceiling as one configured by hand; an existing one keeps its own.
            if data.access_rules is None and not TenantAdminService.is_configured(data.tenant_id):
                data = data.model_copy(update={"access_rules": await self._fetch_default_access_rules(http_request)})
            try:
                return await TenantAdminService.provision_tenant(data)
            except NotUniqueError:
                raise HTTPException(status_code=409, detail=f"Tenant with name '{data.name}' already exists.")

        return self

    def update_tenant_metadata(self, route: str = _TENANT_ROUTE) -> Self:
        @self.router.patch(route, tags=self.tags)
        async def update_tenant_metadata(
            tenant_id: str,
            data: UpdateTenantMetadataRequest,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> TenantResponse:
            """Updates a tenant's name, description, or access rules. Not allowed on orphaned tenants."""
            try:
                return await TenantAdminService.update_tenant_metadata(tenant_id, data)
            except NotUniqueError:
                raise HTTPException(status_code=409, detail=f"Tenant with name '{data.name}' already exists.")

        return self

    def export_access_rules(self, route: str = f"{_TENANT_ROUTE}/access-rules/export") -> Self:
        @self.router.get(route, tags=self.tags)
        async def export_access_rules(
            tenant_id: str,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> AccessRulesExportResponse:
            """Returns the tenant-level rules and every role with its rules as an editable YAML file."""
            return TenantAccessRulesService.export_file(tenant_id)

        return self

    def preview_access_rules_import(self, route: str = f"{_TENANT_ROUTE}/access-rules/preview") -> Self:
        @self.router.post(route, tags=self.tags)
        async def preview_access_rules_import(
            tenant_id: str,
            data: AccessRulesPreviewRequest,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> AccessRulesImportPreview:
            """Lists each record of the file with its outcome for every action the admin may pick, without changing
            anything."""
            return await TenantAccessRulesService.preview_import(tenant_id, data.content)

        return self

    def import_access_rules(self, route: str = f"{_TENANT_ROUTE}/access-rules/import") -> Self:
        @self.router.post(route, tags=self.tags)
        async def import_access_rules(
            tenant_id: str,
            data: AccessRulesImportRequest,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> AccessRulesImportPreview:
            """Imports the file with the action picked for each record. A file with an invalid line, or an action
            that does not fit its record, is rejected whole (422) and nothing is written."""
            return await TenantAccessRulesService.import_file(tenant_id, data)

        return self

    def delete_tenant_metadata(self, route: str = _TENANT_ROUTE) -> Self:
        @self.router.delete(route, status_code=status.HTTP_204_NO_CONTENT, tags=self.tags)
        async def delete_tenant_metadata(
            tenant_id: str,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> None:
            """Removes the MongoDB metadata for the tenant. Allowed on both active and orphaned rows.

            The Keycloak group (if present) is not touched — manage it in the Keycloak admin console.
            The last remaining tenant cannot be deleted (409); any tenant may be deleted as long as at
            least one other tenant exists.
            """
            await TenantAdminService.delete_tenant_metadata(tenant_id)

        return self

    async def _fetch_default_access_rules(self, http_request: Request) -> list[str]:
        """Proxied to the platform API, which owns the model-gateway connection. ``active`` resolves to the
        acting sysadmin's own tenant — the response does not depend on which tenant asks."""
        base_url = PlatformAccessProxy.base_url_or_raise(self._runner.platform_api_base_url)
        return await PlatformAccessProxy.fetch_default_tenant_rules(
            base_url, AuthHandler.ACTIVE_TENANT_SLUG, http_request
        )

    async def _fetch_tenant_access_matrix(
        self, http_request: Request, tenant_ids: list[str] | None
    ) -> AccessMatrixResponse:
        """Proxied to the platform API like the default rules; the matrix does not depend on which tenant asks."""
        base_url = PlatformAccessProxy.base_url_or_raise(self._runner.platform_api_base_url)
        return await PlatformAccessProxy.fetch_tenant_access_matrix(
            base_url, AuthHandler.ACTIVE_TENANT_SLUG, http_request, tenant_ids
        )
