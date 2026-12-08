"""`DefaultTenantAgentService.reconcile` against the real stores, the real create validation and LiteLLM's listing.

The blueprint is announced the way discovery stores it, from an `AgentConfig` whose template names a model; only the
HTTP answer of LiteLLM's `/v1/model/info` is served by a mock transport. The access and profile saves must run on the
event loop, since the hooks they fire schedule OpenWebUI syncs there.
"""

import asyncio
from collections.abc import Iterator
from typing import Annotated, Any, Self
from unittest.mock import AsyncMock, PropertyMock, patch

import httpx
import pytest
from mongoengine import connect, disconnect, signals
from pydantic import Field
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.form import ConfigSpecs
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.infrastructure import AIHubSettings, LiteLLMProxySettings, MongoSettings
from swiss_ai_hub.core.persistence import (
    AgentClassEntity,
    AgentConfigChangeHook,
    AgentConfigEntityDocument,
    DefaultTenantAgentGrant,
    TenantMetadataEntity,
)
from swiss_ai_hub.core.persistence.access.access_change_hook import AccessChangeHook
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.form.stored_config_specs import StoredConfigSpecs

from swiss_ai_hub.api.i18n.api_locale_handler import ApiLocaleHandler
from swiss_ai_hub.api.services.default_tenant_agent_service import DefaultTenantAgentService

pytestmark = pytest.mark.beanie

ANSWERING_MODEL = "text-generation/Kimi-K2.6"
TENANT_ID = "tenant-default-agent-it"
AGENT_ID = "general-assistant-0123456789ab"
CEILING = ["aihub.user.service.>", "aihub.admin.agent.UniversalAgent"]


class _AssistantConfig(AgentConfig):
    llm: Annotated[LLMConfig, Field(description="The answering model")]

    @classmethod
    def as_form(cls) -> Self:
        base = AgentConfig.as_form()
        return cls(
            agent_id=base.agent_id,
            name=base.name,
            description=base.description,
            icon=base.icon,
            llm=LLMConfig.as_form(include_default_parameter=False),
        )


async def _announce(template_llm: dict[str, Any] | None = None) -> None:
    form = _AssistantConfig.as_form()
    template = _AssistantConfig(
        agent_id=DefaultTenantAgentGrant.TEMPLATE_ID,
        name=LocaleString(en="General Assistant", de="Allgemeiner Assistent"),
        description=LocaleString(en="Everyday assistant"),
        icon="mdi:assistant",
        llm=LLMConfig(model_name=ANSWERING_MODEL),
    ).to_template_data(form)
    template_data = template.model_dump()
    if template_llm is not None:
        template_data["llm"] = template_llm
    await AgentClassEntity(
        agent_class=DefaultTenantAgentGrant.AGENT_CLASS,
        form=[element.model_dump() for element in form.to_formkit_form()],
        agent_config_specs=StoredConfigSpecs.from_specs(
            ConfigSpecs.from_form(form, DefaultTenantAgentGrant.AGENT_CLASS)
        ),
        is_conversational=True,
        start_events=[],
        stop_events=[],
        network_graph={},
        templates=[template_data],
    ).insert()


def _listing(*names: str) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v1/model/info")
        return httpx.Response(
            200, json={"data": [{"model_name": name, "model_info": {"mode": "chat"}} for name in names]}
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(answer), base_url="http://litellm")


@pytest.fixture
def stores() -> Iterator[None]:
    """Real tenants and roles; the shared tenant mock answers every id with the test tenant, so it is undone here."""
    connect(db=AIHubSettings().MONGO_MAIN_DB_NAME, host=MongoSettings().CONNECTION_STRING.get_secret_value())
    with (
        signals.post_save.muted(),
        signals.post_delete.muted(),
    ):
        TenantMetadataEntity.objects(id=TENANT_ID).delete()
        RoleEntity.objects(tenant_id=TENANT_ID).delete()
    with patch.object(
        TenantMetadataEntity,
        "get_metadata_by_tenant_id",
        side_effect=lambda tenant_id: TenantMetadataEntity.objects(id=tenant_id).first(),
    ):
        yield
    with signals.post_save.muted(), signals.post_delete.muted():
        TenantMetadataEntity.objects(id=TENANT_ID).delete()
        RoleEntity.objects(tenant_id=TENANT_ID).delete()
    disconnect()


@pytest.fixture(autouse=True)
def _fresh_process_state() -> Iterator[None]:
    DefaultTenantAgentService._warned.clear()
    DefaultTenantAgentService._reported_foreign.clear()
    DefaultTenantAgentService.forget_sweep_state()
    yield
    DefaultTenantAgentService._warned.clear()
    DefaultTenantAgentService._reported_foreign.clear()
    DefaultTenantAgentService.forget_sweep_state()


def _new_tenant(ceiling: list[str]) -> None:
    with signals.post_save.muted():
        TenantMetadataEntity.create_tenant_metadata(
            TENANT_ID, "Default Agent IT", access_rules=ceiling, default_agent_id=AGENT_ID
        )
        RoleEntity(
            name=DefaultTenantAgentGrant.ROLE_NAME, description="Demo", tenant_id=TENANT_ID, access_rules=[]
        ).save()


async def _reconcile(*listed: str) -> None:
    with patch.object(LiteLLMProxySettings, "httpx_aclient", new_callable=PropertyMock, return_value=_listing(*listed)):
        await DefaultTenantAgentService.reconcile(ApiLocaleHandler(locale="en"))


def _role_rules() -> list[str]:
    return RoleEntity.objects(name=DefaultTenantAgentGrant.ROLE_NAME, tenant_id=TENANT_ID).first().access_rules


@pytest.mark.usefixtures("stores")
async def test_a_new_tenant_gets_the_validated_template_under_its_id():
    await _announce()
    _new_tenant(
        DefaultTenantAgentGrant.ceiling_with_instance(CEILING, DefaultTenantAgentGrant.ceiling_level(CEILING), AGENT_ID)
    )

    await _reconcile(ANSWERING_MODEL)

    stored = await AgentConfigEntityDocument.find_for_class_and_id(DefaultTenantAgentGrant.AGENT_CLASS, AGENT_ID)
    assert stored is not None
    assert stored.default_for_tenant_id == TENANT_ID
    assert stored.config_data["agent_id"] == AGENT_ID
    assert stored.config_data["llm"]["model_name"] == ANSWERING_MODEL
    assert stored.name.en == "General Assistant"
    assert AccessChecker.agent_instance_user_rule(DefaultTenantAgentGrant.AGENT_CLASS, AGENT_ID) in _role_rules()
    assert TenantMetadataEntity.get_tenants_awaiting_default_agent() == []


@pytest.mark.usefixtures("stores")
async def test_a_model_the_listing_lacks_keeps_the_tenant_pending():
    await _announce()
    _new_tenant(CEILING)

    await _reconcile("text-generation/gemma-4-31B-it")

    assert await AgentConfigEntityDocument.find_for_class_and_id(DefaultTenantAgentGrant.AGENT_CLASS, AGENT_ID) is None
    assert [tenant.id for tenant in TenantMetadataEntity.get_tenants_awaiting_default_agent()] == [TENANT_ID]


@pytest.mark.usefixtures("stores")
async def test_a_template_the_class_schema_rejects_keeps_the_tenant_pending():
    await _announce(template_llm={"model_name": 42})
    _new_tenant(CEILING)

    await _reconcile(ANSWERING_MODEL)

    assert await AgentConfigEntityDocument.find_for_class_and_id(DefaultTenantAgentGrant.AGENT_CLASS, AGENT_ID) is None
    assert [tenant.id for tenant in TenantMetadataEntity.get_tenants_awaiting_default_agent()] == [TENANT_ID]


@pytest.fixture
def hooks_connected() -> Iterator[tuple[AsyncMock, AsyncMock]]:
    """Both hooks as the lifespan connects them, with their provisioners replaced; the session fixture keeps the real
    `AccessChangeHook.connect` from wiring signals, so its receiver is connected here the same way."""
    access_provisioner, agent_provisioner = AsyncMock(), AsyncMock()

    def on_access_change(sender: type, document: Any, **kwargs: Any) -> None:
        AccessChangeHook._schedule_sync()

    saved = {
        hook: (hook._connected, hook._provisioner, hook._debounce_task)
        for hook in (AccessChangeHook, AgentConfigChangeHook)
    }
    for hook, provisioner in ((AccessChangeHook, access_provisioner), (AgentConfigChangeHook, agent_provisioner)):
        hook._connected, hook._provisioner, hook._debounce_task = True, provisioner, None
    for entity in (RoleEntity, TenantMetadataEntity):
        signals.post_save.connect(on_access_change, sender=entity, weak=False)
    yield access_provisioner, agent_provisioner
    for entity in (RoleEntity, TenantMetadataEntity):
        signals.post_save.disconnect(on_access_change, sender=entity)
    for hook, (connected, provisioner, task) in saved.items():
        if hook._debounce_task is not None:
            hook._debounce_task.cancel()
        hook._connected, hook._provisioner, hook._debounce_task = connected, provisioner, task


@pytest.mark.usefixtures("stores")
async def test_the_access_and_profile_saves_schedule_their_syncs_on_the_event_loop(hooks_connected):
    """The ceiling rule an admin removed is re-added, the role granted and the profile inserted: each save's hook
    creates its debounce task, which raises outside a running loop and would leave the tenant pending."""
    await _announce()
    _new_tenant(CEILING)

    await _reconcile(ANSWERING_MODEL)

    assert TenantMetadataEntity.get_tenants_awaiting_default_agent() == []
    assert AccessChecker.agent_instance_admin_rule(DefaultTenantAgentGrant.AGENT_CLASS, AGENT_ID) in (
        TenantMetadataEntity.objects(id=TENANT_ID).first().access_rules
    )
    assert AccessChangeHook._debounce_task is not None
    assert AgentConfigChangeHook._debounce_task is not None
    assert asyncio.get_running_loop() is AccessChangeHook._debounce_task.get_loop()
