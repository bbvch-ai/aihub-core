"""Default assistants are provided after a discovery round, only once enabled and only by the recorder-lease holder."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from swiss_ai_hub.api.services.agent_endpoints_discovery_service import AgentEndpointsDiscoveryService
from swiss_ai_hub.api.services.default_tenant_agent_service import DefaultTenantAgentService


def _service(*, holds_lease: bool, enabled: bool) -> AgentEndpointsDiscoveryService:
    service = object.__new__(AgentEndpointsDiscoveryService)
    service.locale_handler = AsyncMock()
    service._recorder_lease = SimpleNamespace(held=AsyncMock(return_value=holds_lease))
    service._default_tenant_agents_enabled = False
    if enabled:
        service.enable_default_tenant_agents()
    return service


@pytest.fixture
def reconcile():
    with patch.object(DefaultTenantAgentService, "reconcile", new_callable=AsyncMock) as reconcile:
        yield reconcile


@pytest.fixture
def forget():
    with patch.object(DefaultTenantAgentService, "forget_sweep_state") as forget:
        yield forget


@pytest.mark.asyncio
async def test_nothing_is_provided_until_the_lifespan_enables_it(reconcile, forget):
    await _service(holds_lease=True, enabled=False)._provide_default_tenant_agents()

    reconcile.assert_not_awaited()
    forget.assert_called_once()


@pytest.mark.asyncio
async def test_without_the_lease_the_sweep_sightings_are_cleared(reconcile, forget):
    await _service(holds_lease=False, enabled=True)._provide_default_tenant_agents()

    reconcile.assert_not_awaited()
    forget.assert_called_once()


@pytest.mark.asyncio
async def test_the_lease_holder_reconciles_in_the_rounds_locale(reconcile, forget):
    service = _service(holds_lease=True, enabled=True)

    await service._provide_default_tenant_agents()

    reconcile.assert_awaited_once_with(service.locale_handler)
    forget.assert_not_called()


@pytest.mark.asyncio
async def test_a_failing_reconcile_does_not_fail_the_round(reconcile, forget):
    reconcile.side_effect = RuntimeError("Mongo down")

    await _service(holds_lease=True, enabled=True)._provide_default_tenant_agents()

    reconcile.assert_awaited_once()


@pytest.mark.asyncio
async def test_it_runs_after_the_rounds_other_syncs():
    service = _service(holds_lease=True, enabled=True)
    order: list[str] = []
    with (
        patch.object(
            service, "_sync_agent_instances_to_provisioners", AsyncMock(side_effect=lambda: order.append("sync"))
        ),
        patch.object(service, "_sync_knowledge_to_openwebui", AsyncMock(side_effect=lambda: order.append("knowledge"))),
        patch.object(service, "_provide_default_tenant_agents", AsyncMock(side_effect=lambda: order.append("default"))),
    ):
        await service._after_round()

    assert order[-1] == "default"
