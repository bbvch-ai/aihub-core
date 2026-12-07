import asyncio
from typing import TYPE_CHECKING

from swiss_ai_hub.core.auth import AccessChecker, KeycloakAdminService
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence import TenantMetadataEntity

from swiss_ai_hub.api.routes.access.access_matrix_evaluator import AccessMatrixEvaluator
from swiss_ai_hub.api.routes.access.access_matrix_resource_catalog import AccessMatrixResourceCatalog
from swiss_ai_hub.api.routes.access.dto.access_matrix_response import AccessMatrixResponse
from swiss_ai_hub.api.routes.access.dto.access_matrix_tenant import AccessMatrixTenant

if TYPE_CHECKING:
    from swiss_ai_hub.core.runners import Runner


# Evaluating is linear in tenants and runs in pure Python holding the GIL (about 46 ms per tenant at 800 rows), and
# the page is read one handful of tenants at a time, so a request names at most this many.
MAX_MATRIX_TENANTS = 7


class AccessMatrixService:
    """Builds the sysadmin's matrix of the active tenants' effective access to every resource."""

    @staticmethod
    @trace_fn
    async def build_tenant_matrix(
        runner: "Runner", t: LocaleHandler, tenant_ids: list[str] | None = None
    ) -> AccessMatrixResponse:
        """Each tenant is evaluated on its own rules as both tiers, never as a sysadmin, the same way the
        tenant-ceiling editor evaluates a draft. A metadata row without a Keycloak group (orphaned) is no
        tenant anyone can act in, so it gets no column, and neither does an id that names no active tenant."""
        selected = AccessMatrixService._selected_tenants(await AccessMatrixService._active_tenants(), tenant_ids)
        subjects = {
            entity.id: AccessChecker(
                user_access_rules=list(entity.access_rules), tenant_access_rules=list(entity.access_rules)
            )
            for entity in selected
        }
        resources, unavailable_types = await AccessMatrixResourceCatalog.build(runner, t)
        rows = await asyncio.to_thread(AccessMatrixEvaluator.evaluate, resources, subjects)
        return AccessMatrixResponse(
            tenants=[AccessMatrixTenant.from_entity(entity) for entity in selected],
            rows=rows,
            unavailable_types=unavailable_types,
            max_tenants=MAX_MATRIX_TENANTS,
        )

    @staticmethod
    async def _active_tenants() -> list[TenantMetadataEntity]:
        entities = list(TenantMetadataEntity.objects.only("id", "name", "access_rules"))
        existing_ids = await KeycloakAdminService.filter_existing_tenant_ids([entity.id for entity in entities])
        return sorted((entity for entity in entities if entity.id in existing_ids), key=lambda e: e.name.lower())

    @staticmethod
    def _selected_tenants(
        active: list[TenantMetadataEntity], tenant_ids: list[str] | None
    ) -> list[TenantMetadataEntity]:
        """Without a selection, the first tenants by name, so the page opens on a matrix rather than a picker."""
        if tenant_ids is None:
            return active[:MAX_MATRIX_TENANTS]
        wanted = set(tenant_ids)
        return [entity for entity in active if entity.id in wanted]
