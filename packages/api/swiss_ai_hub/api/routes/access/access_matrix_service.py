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


class AccessMatrixService:
    """Builds the sysadmin's matrix of every active tenant's effective access to every resource."""

    @staticmethod
    @trace_fn
    async def build_tenant_matrix(runner: "Runner", t: LocaleHandler) -> AccessMatrixResponse:
        """Each tenant is evaluated on its own rules as both tiers, never as a sysadmin, the same way the
        tenant-ceiling editor evaluates a draft. A metadata row without a Keycloak group (orphaned) is no
        tenant anyone can act in, so it gets no column."""
        entities = list(TenantMetadataEntity.objects.only("id", "name", "access_rules"))
        existing_ids = await KeycloakAdminService.filter_existing_tenant_ids([entity.id for entity in entities])
        active = sorted((entity for entity in entities if entity.id in existing_ids), key=lambda e: e.name.lower())
        subjects = {
            entity.id: AccessChecker(
                user_access_rules=list(entity.access_rules), tenant_access_rules=list(entity.access_rules)
            )
            for entity in active
        }
        resources, unavailable_types = await AccessMatrixResourceCatalog.build(runner, t)
        rows = await asyncio.to_thread(AccessMatrixEvaluator.evaluate, resources, subjects)
        return AccessMatrixResponse(
            tenants=[AccessMatrixTenant.from_entity(entity) for entity in active],
            rows=rows,
            unavailable_types=unavailable_types,
        )
