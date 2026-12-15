"""`DefaultTenantAgentService`: a new tenant gets its default assistant once it can work, and loses it with the tenant.

Mongo, discovery and LiteLLM are replaced by `_World`, an in-memory stand-in that keeps what each round reads and
writes; the model checks are the real `ModelLimitValidator` on the real `LLMConfig` sub-form.
"""

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated, Any
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest
from fastapi import HTTPException
from pydantic import Field, TypeAdapter
from swiss_ai_hub.core.form import ALL_FORM_OPTIONS, Form, FormkitElement
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.persistence import (
    AgentClassEntity,
    AgentConfigEntityDocument,
    DefaultTenantAgentGrant,
    TenantMetadataEntity,
)

from swiss_ai_hub.api.i18n.api_locale_handler import ApiLocaleHandler
from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.model.dto.model_dto import ModelDTO
from swiss_ai_hub.api.routes.model.model_service import ModelService
from swiss_ai_hub.api.services.default_tenant_agent_service import DefaultTenantAgentService

ANSWERING_MODEL = "text-generation/Kimi-K2.6"
OTHER_MODEL = "text-generation/gemma-4-31B-it"
_LOGGER = "swiss_ai_hub.api.services.default_tenant_agent_service"


class _TemplateConfig(Form):
    llm: Annotated[LLMConfig, Field(description="The answering model")]


def _form_elements() -> list[FormkitElement]:
    stored = [
        element.model_dump(by_alias=True) for element in _TemplateConfig(llm=LLMConfig.as_form()).to_formkit_form()
    ]
    return TypeAdapter(list[ALL_FORM_OPTIONS]).validate_python(stored)


def _template(model: str = ANSWERING_MODEL, accept_images: bool = False) -> dict[str, Any]:
    return {
        "agent_id": DefaultTenantAgentGrant.TEMPLATE_ID,
        "name": {"en": "General Assistant"},
        "llm": {"model_name": model, "default_parameter": {"accept_images": accept_images}},
    }


def _listed(name: str, supports_vision: bool = True) -> ModelDTO:
    return ModelDTO.model_validate(
        {
            "model_name": name,
            "model_info": {"mode": "chat", "max_input_tokens": 8192, "supports_vision": supports_vision},
        }
    )


class _World:
    """What the reconciler reads and writes: tenants with the default agent id chosen at creation, profiles by id."""

    def __init__(self) -> None:
        self.tenants: dict[str, str] = {}
        self.done: set[str] = set()
        self.profiles: dict[str, SimpleNamespace] = {}
        self.class_entity: Mock | None = Mock()
        self.class_entity.templates = [_template()]
        self.class_entity.form_elements = _form_elements()
        self.class_entity.is_online_since.return_value = True
        self.catalogue: list[ModelDTO] | Exception = [_listed(ANSWERING_MODEL)]
        self.rejection: HTTPException | None = None
        self.ceiling_grants = True
        self.has_role = True
        self.failing_tenants: set[str] = set()
        self.deleted_after_listing: set[str] = set()
        self.validated: list[tuple[str, dict[str, Any]]] = []
        self.inserted: list[tuple[str, dict[str, Any], str | None]] = []
        self.deleted: list[tuple[str, str]] = []

    def add_tenant(self, tenant_id: str, agent_id: str | None = None) -> str:
        self.tenants[tenant_id] = agent_id or f"{DefaultTenantAgentGrant.TEMPLATE_ID}-{tenant_id}"
        return self.tenants[tenant_id]

    def add_profile(self, agent_id: str, default_for_tenant_id: str | None) -> None:
        self.profiles[agent_id] = SimpleNamespace(
            agent_class=DefaultTenantAgentGrant.AGENT_CLASS,
            agent_id=agent_id,
            default_for_tenant_id=default_for_tenant_id,
        )

    def pending(self) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(id=tenant_id, default_agent_id=agent_id)
            for tenant_id, agent_id in self.tenants.items()
            if tenant_id not in self.done
        ]

    def metadata(self, tenant_id: str) -> SimpleNamespace | None:
        if tenant_id not in self.tenants or tenant_id in self.deleted_after_listing:
            return None
        return SimpleNamespace(id=tenant_id, default_agent_id=self.tenants[tenant_id])

    def mark(self, tenant_id: str) -> bool:
        self.done.add(tenant_id)
        return True

    def ensure_ceiling(self, tenant_id: str, agent_id: str) -> bool:
        if tenant_id in self.failing_tenants:
            raise RuntimeError(f"Mongo hiccup for {tenant_id}")
        return self.ceiling_grants

    async def validate(self, class_entity: Any, agent_id: str, configuration: dict[str, Any], t: Any) -> tuple:
        if self.rejection is not None:
            raise self.rejection
        self.validated.append((agent_id, configuration))
        return configuration, Mock()

    async def catalogue_models(self) -> list[ModelDTO]:
        if isinstance(self.catalogue, Exception):
            raise self.catalogue
        return self.catalogue

    async def insert(
        self, class_entity: Any, agent_id: str, config: dict[str, Any], config_instance: Any, default_for_tenant_id=None
    ) -> SimpleNamespace:
        self.inserted.append((agent_id, config, default_for_tenant_id))
        self.add_profile(agent_id, default_for_tenant_id)
        return self.profiles[agent_id]

    async def delete(self, agent_class: str, agent_id: str) -> None:
        if agent_id not in self.profiles:
            raise HTTPException(status_code=404, detail="gone")
        del self.profiles[agent_id]
        self.deleted.append((agent_class, agent_id))

    async def default_profiles(self) -> list[SimpleNamespace]:
        return [profile for profile in self.profiles.values() if profile.default_for_tenant_id is not None]


@pytest.fixture(autouse=True)
def _fresh_process_state() -> Iterator[None]:
    """The warned keys and sightings are per process; each test starts as a fresh process."""
    for state in (
        DefaultTenantAgentService._warned,
        DefaultTenantAgentService._reported_foreign,
        DefaultTenantAgentService._previous_orphans,
    ):
        state.clear()
    yield
    for state in (
        DefaultTenantAgentService._warned,
        DefaultTenantAgentService._reported_foreign,
        DefaultTenantAgentService._previous_orphans,
    ):
        state.clear()


@pytest.fixture
def world() -> Iterator[_World]:
    world = _World()
    with (
        patch.object(TenantMetadataEntity, "get_tenants_awaiting_default_agent", side_effect=world.pending),
        patch.object(TenantMetadataEntity, "get_metadata_by_tenant_id", side_effect=world.metadata),
        patch.object(TenantMetadataEntity, "mark_default_agent_created", side_effect=world.mark),
        patch.object(TenantMetadataEntity, "count_tenants", side_effect=lambda: len(world.tenants)),
        patch.object(TenantMetadataEntity, "get_default_agent_pairs", side_effect=lambda: set(world.tenants.items())),
        patch.object(AgentClassEntity, "get_by_agent_class", AsyncMock(side_effect=lambda _: world.class_entity)),
        patch.object(AgentClassEntity, "online_threshold", AsyncMock(return_value=datetime.now(UTC))),
        patch.object(ModelService, "get_catalog", AsyncMock(side_effect=world.catalogue_models)),
        patch.object(AgentService, "validated_instance_config", AsyncMock(side_effect=world.validate)),
        patch.object(AgentService, "insert_instance", AsyncMock(side_effect=world.insert)),
        patch.object(AgentService, "delete_agent_instance", AsyncMock(side_effect=world.delete)),
        patch.object(
            AgentConfigEntityDocument,
            "find_for_class_and_id",
            AsyncMock(side_effect=lambda _, agent_id: world.profiles.get(agent_id)),
        ),
        patch.object(AgentConfigEntityDocument, "find_default_profiles", AsyncMock(side_effect=world.default_profiles)),
        patch.object(DefaultTenantAgentGrant, "ensure_ceiling_rule", side_effect=world.ensure_ceiling),
        patch.object(DefaultTenantAgentGrant, "ensure_role_rule", side_effect=lambda *_: world.has_role),
    ):
        yield world


async def _round() -> None:
    await DefaultTenantAgentService.reconcile(ApiLocaleHandler(locale="en"))


def _records(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == _LOGGER and record.levelno == level]


class TestProvisioning:
    @pytest.mark.asyncio
    async def test_the_profile_is_the_template_under_the_tenants_agent_id(self, world: _World):
        agent_id = world.add_tenant("acme")

        await _round()

        [(stored_id, config, tenant_id)] = world.inserted
        assert (stored_id, tenant_id) == (agent_id, "acme")
        assert config["agent_id"] == agent_id
        assert config["llm"] == _template()["llm"]
        assert world.class_entity.templates == [_template()]
        assert world.done == {"acme"}

    @pytest.mark.asyncio
    async def test_a_done_tenant_is_never_looked_at_again(self, world: _World):
        world.add_tenant("acme")
        await _round()

        await _round()

        assert len(world.inserted) == 1
        DefaultTenantAgentGrant.ensure_ceiling_rule.assert_called_once()

    @pytest.mark.asyncio
    async def test_each_pending_tenant_gets_its_own_assistant(self, world: _World):
        first = world.add_tenant("acme")
        second = world.add_tenant("globex")

        await _round()

        assert {(agent_id, tenant_id) for agent_id, _, tenant_id in world.inserted} == {
            (first, "acme"),
            (second, "globex"),
        }
        assert world.done == {"acme", "globex"}

    @pytest.mark.asyncio
    async def test_a_profile_saved_before_a_crash_is_kept_and_the_tenant_finishes(self, world: _World):
        agent_id = world.add_tenant("acme")
        world.add_profile(agent_id, "acme")

        await _round()

        assert world.inserted == []
        DefaultTenantAgentGrant.ensure_role_rule.assert_called_once_with("acme", agent_id)
        assert world.done == {"acme"}

    @pytest.mark.asyncio
    async def test_a_failed_insert_leaves_the_tenant_pending_for_the_next_round(self, world: _World):
        world.add_tenant("acme")
        with patch.object(AgentService, "insert_instance", AsyncMock(side_effect=RuntimeError("Mongo down"))):
            await _round()
        assert world.done == set()

        await _round()

        assert len(world.inserted) == 1
        assert world.done == {"acme"}

    @pytest.mark.asyncio
    async def test_one_tenants_failure_does_not_stop_the_others(self, world: _World, caplog):
        world.add_tenant("acme")
        world.add_tenant("globex")
        world.failing_tenants = {"acme"}

        await _round()

        assert [tenant_id for _, _, tenant_id in world.inserted] == ["globex"]
        assert world.done == {"globex"}
        assert any("acme" in message for message in _records(caplog, logging.ERROR))

    @pytest.mark.asyncio
    async def test_a_foreign_profile_under_the_id_keeps_the_tenant_waiting_and_is_reported_once(
        self, world: _World, caplog
    ):
        agent_id = world.add_tenant("acme")
        world.add_profile(agent_id, None)

        await _round()
        await _round()

        assert world.inserted == []
        assert world.done == set()
        DefaultTenantAgentGrant.ensure_role_rule.assert_not_called()
        assert len([message for message in _records(caplog, logging.ERROR) if agent_id in message]) == 1


class TestNothingIsResolvedWithoutWork:
    """R24: the class, template and LiteLLM are only asked while a tenant waits, and the sweep never waits on them."""

    @pytest.mark.asyncio
    async def test_nothing_is_resolved_while_no_tenant_is_pending(self, world: _World):
        world.add_tenant("acme")
        world.done.add("acme")

        await _round()

        AgentClassEntity.get_by_agent_class.assert_not_awaited()
        AgentService.validated_instance_config.assert_not_awaited()
        ModelService.get_catalog.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_sweep_runs_while_the_models_are_missing(self, world: _World):
        world.add_tenant("acme")
        world.catalogue = [_listed(OTHER_MODEL)]
        world.add_profile("general-assistant-gone", "deleted-tenant")

        await _round()
        await _round()

        assert world.deleted == [(DefaultTenantAgentGrant.AGENT_CLASS, "general-assistant-gone")]
        assert world.inserted == []

    @pytest.mark.asyncio
    async def test_the_sweep_runs_while_no_tenant_is_pending(self, world: _World):
        world.add_tenant("acme")
        world.done.add("acme")
        world.add_profile("general-assistant-gone", "deleted-tenant")

        await _round()
        await _round()

        assert world.deleted == [(DefaultTenantAgentGrant.AGENT_CLASS, "general-assistant-gone")]


def _offline(world: _World) -> None:
    world.class_entity.is_online_since.return_value = False


def _without_template(world: _World) -> None:
    world.class_entity.templates = [{"agent_id": "hr-assistant"}]


def _gateway_down(world: _World) -> None:
    world.catalogue = httpx.ConnectError("connection refused")


def _beyond_the_models_limits(world: _World) -> None:
    world.class_entity.templates = [_template(accept_images=True)]
    world.catalogue = [_listed(ANSWERING_MODEL, supports_vision=False)]


def _rejected_by_the_class(world: _World) -> None:
    world.rejection = HTTPException(status_code=400, detail="Configuration validation failed: llm.model_name")


def _model_not_listed(world: _World) -> None:
    world.catalogue = [_listed(OTHER_MODEL)]


def _class_absent(world: _World) -> None:
    world.class_entity = None


_SKIPS = {
    "class offline": _offline,
    "template missing": _without_template,
    "catalogue unreachable": _gateway_down,
    "validator violation": _beyond_the_models_limits,
    "template rejected": _rejected_by_the_class,
    "model not listed": _model_not_listed,
}


class TestSkips:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("cause", list(_SKIPS.values()), ids=list(_SKIPS))
    async def test_the_tenant_stays_pending(self, world: _World, cause):
        world.add_tenant("acme")
        cause(world)

        await _round()

        assert world.inserted == []
        assert world.done == set()
        DefaultTenantAgentGrant.ensure_ceiling_rule.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_model_litellm_does_not_list_creates_nothing_and_keeps_the_tenant_pending(
        self, world: _World, caplog
    ):
        world.add_tenant("acme")
        _model_not_listed(world)

        await _round()

        assert world.inserted == []
        assert world.done == set()
        [warning] = _records(caplog, logging.WARNING)
        assert ANSWERING_MODEL in warning

    @pytest.mark.asyncio
    async def test_the_profile_is_created_once_the_missing_model_is_listed(self, world: _World):
        world.add_tenant("acme")
        _model_not_listed(world)
        await _round()

        world.catalogue = [_listed(OTHER_MODEL), _listed(ANSWERING_MODEL)]
        await _round()

        assert len(world.inserted) == 1
        assert world.done == {"acme"}


class TestWarnings:
    """R25: one warning per cause and process, keyed by the cause and never by the message text."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("cause", list(_SKIPS.values()), ids=list(_SKIPS))
    async def test_each_failure_warns_once_per_key(self, world: _World, caplog, cause):
        caplog.set_level(logging.DEBUG, logger=_LOGGER)
        world.add_tenant("acme")
        cause(world)

        await _round()
        await _round()

        assert len(_records(caplog, logging.WARNING)) == 1
        assert len(_records(caplog, logging.DEBUG)) == 1

    @pytest.mark.asyncio
    async def test_the_catalogue_key_is_the_exception_type_or_status_not_the_message(self, world: _World, caplog):
        world.add_tenant("acme")
        world.catalogue = httpx.ConnectError("connection refused")
        await _round()
        world.catalogue = httpx.ConnectError("name or service not known")
        await _round()

        assert len(_records(caplog, logging.WARNING)) == 1

        world.catalogue = httpx.ReadTimeout("timed out")
        await _round()

        assert len(_records(caplog, logging.WARNING)) == 2

    @pytest.mark.asyncio
    async def test_a_successful_resolve_lets_the_same_failure_warn_again(self, world: _World, caplog):
        world.add_tenant("acme")
        _offline(world)
        await _round()

        world.class_entity.is_online_since.return_value = True
        await _round()
        world.add_tenant("globex")
        _offline(world)
        await _round()

        assert len(_records(caplog, logging.WARNING)) == 2

    @pytest.mark.asyncio
    async def test_an_absent_class_logs_at_info(self, world: _World, caplog):
        caplog.set_level(logging.INFO, logger=_LOGGER)
        world.add_tenant("acme")
        _class_absent(world)

        await _round()
        await _round()

        assert _records(caplog, logging.WARNING) == []
        assert len([message for message in _records(caplog, logging.INFO) if "never been discovered" in message]) == 1
        assert world.done == set()


class TestAdminChanges:
    """R8: what an admin changed between the tenant's creation and its default assistant."""

    @pytest.mark.asyncio
    async def test_a_deleted_role_still_finishes_the_tenant(self, world: _World, caplog):
        caplog.set_level(logging.INFO, logger=_LOGGER)
        world.add_tenant("acme")
        world.has_role = False

        await _round()

        assert len(world.inserted) == 1
        assert world.done == {"acme"}
        assert any(DefaultTenantAgentGrant.ROLE_NAME in message for message in _records(caplog, logging.INFO))

    @pytest.mark.asyncio
    async def test_a_profile_an_admin_deleted_is_not_created_again(self, world: _World):
        agent_id = world.add_tenant("acme")
        await _round()
        del world.profiles[agent_id]

        await _round()
        await _round()

        assert len(world.inserted) == 1

    @pytest.mark.asyncio
    async def test_a_ceiling_that_withdrew_universal_agent_finishes_the_tenant_without_an_assistant(
        self, world: _World
    ):
        world.add_tenant("acme")
        world.ceiling_grants = False

        await _round()

        assert world.inserted == []
        DefaultTenantAgentGrant.ensure_role_rule.assert_not_called()
        assert world.done == {"acme"}

    @pytest.mark.asyncio
    async def test_a_tenant_deleted_after_the_pending_read_is_left_alone(self, world: _World, caplog):
        caplog.set_level(logging.DEBUG, logger=_LOGGER)
        world.add_tenant("acme")
        world.deleted_after_listing.add("acme")

        await _round()

        assert world.inserted == []
        DefaultTenantAgentGrant.ensure_ceiling_rule.assert_not_called()
        TenantMetadataEntity.mark_default_agent_created.assert_not_called()
        assert not any("no longer grants" in message for message in _records(caplog, logging.INFO))
        assert any("was deleted" in message for message in _records(caplog, logging.DEBUG))

    @pytest.mark.asyncio
    async def test_the_ceiling_rule_is_ensured_once_before_the_profile_is_created(self, world: _World):
        agent_id = world.add_tenant("acme")
        order: list[str] = []
        DefaultTenantAgentGrant.ensure_ceiling_rule.side_effect = lambda *_: order.append("ceiling") or True

        async def insert(*args: Any, **kwargs: Any) -> SimpleNamespace:
            order.append("profile")
            return await world.insert(*args, **kwargs)

        AgentService.insert_instance.side_effect = insert

        await _round()
        await _round()

        assert order == ["ceiling", "profile"]
        DefaultTenantAgentGrant.ensure_ceiling_rule.assert_called_once_with("acme", agent_id)


class TestSweep:
    @pytest.mark.asyncio
    async def test_no_default_profiles_reads_no_tenants(self, world: _World):
        world.add_tenant("acme")
        world.done.add("acme")

        await _round()

        TenantMetadataEntity.count_tenants.assert_not_called()
        TenantMetadataEntity.get_default_agent_pairs.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_empty_tenant_collection_deletes_nothing(self, world: _World):
        world.add_profile("general-assistant-a", "acme")

        for _ in range(3):
            await _round()

        assert world.deleted == []
        TenantMetadataEntity.get_default_agent_pairs.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_orphan_seen_once_is_kept(self, world: _World):
        world.add_tenant("acme")
        world.done.add("acme")
        world.add_profile("general-assistant-gone", "deleted-tenant")

        await _round()

        assert world.deleted == []

    @pytest.mark.asyncio
    async def test_an_orphan_seen_twice_is_deleted_and_the_live_tenants_kept(self, world: _World):
        kept = world.add_tenant("acme")
        world.done.add("acme")
        world.add_profile(kept, "acme")
        world.add_profile("general-assistant-gone", "deleted-tenant")

        await _round()
        await _round()

        assert world.deleted == [(DefaultTenantAgentGrant.AGENT_CLASS, "general-assistant-gone")]
        assert kept in world.profiles

    @pytest.mark.asyncio
    async def test_a_tenant_configured_again_loses_its_old_assistant(self, world: _World):
        world.add_tenant("acme", "general-assistant-new")
        world.done.add("acme")
        world.add_profile("general-assistant-old", "acme")

        await _round()
        await _round()

        assert world.deleted == [(DefaultTenantAgentGrant.AGENT_CLASS, "general-assistant-old")]

    @pytest.mark.asyncio
    async def test_a_tenant_that_reappears_between_sightings_keeps_its_assistant(self, world: _World):
        world.add_tenant("globex")
        world.done.add("globex")
        world.add_profile("general-assistant-acme", "acme")
        await _round()

        world.add_tenant("acme", "general-assistant-acme")
        world.done.add("acme")
        await _round()
        await _round()

        assert world.deleted == []

    @pytest.mark.asyncio
    async def test_a_profile_already_gone_is_ignored_and_the_others_still_swept(self, world: _World):
        world.add_tenant("globex")
        world.done.add("globex")
        world.add_profile("general-assistant-a", "deleted-a")
        world.add_profile("general-assistant-b", "deleted-b")
        await _round()

        async def gone_then_delete(agent_class: str, agent_id: str) -> None:
            if agent_id == "general-assistant-a":
                raise HTTPException(status_code=404, detail="gone")
            await world.delete(agent_class, agent_id)

        with patch.object(AgentService, "delete_agent_instance", AsyncMock(side_effect=gone_then_delete)):
            await _round()

        assert world.deleted == [(DefaultTenantAgentGrant.AGENT_CLASS, "general-assistant-b")]

    @pytest.mark.asyncio
    async def test_a_lease_hand_over_clears_the_sightings(self, world: _World):
        world.add_tenant("globex")
        world.done.add("globex")
        world.add_profile("general-assistant-gone", "deleted-tenant")
        await _round()

        DefaultTenantAgentService.forget_sweep_state()
        await _round()

        assert world.deleted == []

        await _round()

        assert world.deleted == [(DefaultTenantAgentGrant.AGENT_CLASS, "general-assistant-gone")]

    @pytest.mark.asyncio
    async def test_a_failed_sweep_clears_the_sightings_and_does_not_fail_the_round(self, world: _World, caplog):
        world.add_tenant("globex")
        world.done.add("globex")
        world.add_profile("general-assistant-gone", "deleted-tenant")
        await _round()

        with patch.object(TenantMetadataEntity, "get_default_agent_pairs", side_effect=RuntimeError("Mongo down")):
            await _round()
        await _round()

        assert world.deleted == []
        assert any("sweep" in message for message in _records(caplog, logging.ERROR))
