from contextlib import ExitStack
from datetime import datetime
from unittest.mock import AsyncMock, Mock, patch

import pytest
from bson import ObjectId
from fastapi import HTTPException
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent import ToolApprovalRequestEvent, ToolApprovalResponseEvent, UserMessageEvent
from swiss_ai_hub.core.form import ConfigSpecs, Repeater, VectorStoreInput
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.infrastructure import enable_logging
from swiss_ai_hub.core.persistence import ScheduleEntity
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity
from swiss_ai_hub.core.persistence.agents import AgentClassEntity
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import ThreadEntity
from swiss_ai_hub.core.subscribers import AgentNCSubscriber
from swiss_ai_hub.core.topics import AgentInstanceTopic

import swiss_ai_hub.api.routes.agent.agent_service as agent_service_module
from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.agent.dto.agent_config_dto import AgentConfigDTO
from swiss_ai_hub.api.routes.agent.dto.create_agent_instance_request import CreateAgentInstanceRequest
from swiss_ai_hub.api.routes.agent.dto.full_agent_instance_dto import FullAgentInstanceDTO
from swiss_ai_hub.api.routes.agent.dto.minimal_agent_instance_dto import MinimalAgentInstanceDTO
from swiss_ai_hub.api.routes.thread.thread_service import ThreadService
from swiss_ai_hub.api.util.instance_config_helper import InstanceConfigHelper

enable_logging()


@pytest.fixture(autouse=True)
def online_threshold():
    """The threshold is read from completed discovery rounds in Mongo; these tests run without one."""
    with patch.object(AgentClassEntity, "online_threshold", return_value=datetime(2026, 1, 1)) as threshold:
        yield threshold


@pytest.fixture
def sample_agent_config():
    """Create a sample AgentConfig for testing."""
    return AgentConfig(
        agent_id="test_agent_1",
        name=LocaleString(en="Test Agent 1"),
        description=LocaleString(en="A test agent for validation"),
        icon="test-icon",
    )


@pytest.fixture
def sample_agent_class_entity():
    """Create a sample AgentClassEntity for testing (class-level data only, no agent_id)."""
    mock_entity = Mock()
    mock_entity.agent_class = "TestAgent"
    mock_entity.name = LocaleString(en="Test Agent 1")
    mock_entity.description = LocaleString(en="A test agent")
    mock_entity.icon = "test-icon"
    mock_entity.is_conversational = True
    mock_entity.start_events = []
    mock_entity.stop_events = []
    mock_entity.hitl_request_events = []
    mock_entity.hitl_response_events = []
    mock_entity.network_graph = {}
    mock_entity.form = []
    mock_entity.is_online_since.return_value = True
    return mock_entity


@pytest.fixture
def sample_config_entity():
    """Create a sample AgentConfigEntityDocument for testing (instance-level data with agent_id)."""
    mock_entity = Mock()
    mock_entity.agent_class = "TestAgent"
    mock_entity.agent_id = "test_agent_1"
    mock_entity.name = LocaleString(en="Test Agent 1")
    mock_entity.description = LocaleString(en="A test agent instance")
    mock_entity.icon = "test-icon"
    mock_entity.configuration = {}
    return mock_entity


@pytest.fixture
def mock_nats():
    """Create a mock NATS connection."""
    return Mock()


@pytest.fixture
def mock_locale_handler():
    """Create a mock LocaleHandler."""
    return Mock(spec=LocaleHandler)


@pytest.fixture
def mock_user_identity():
    """Create a mock UserIdentity."""
    mock_user = Mock(spec=UserIdentity)
    mock_user.id = "user_123"
    return mock_user


class TestAgentServiceUnit:
    """Unit tests for AgentService methods."""

    @pytest.mark.asyncio
    async def test_get_minimal_agent_instance_success(
        self, sample_agent_class_entity, sample_config_entity, mock_locale_handler
    ):
        """Test get_minimal_agent_instance returns correct MinimalAgentInstanceDTO."""
        with patch.object(AgentClassEntity, "get_by_agent_class") as mock_get_class:
            mock_get_class.return_value = sample_agent_class_entity

            with patch.object(AgentConfigEntityDocument, "find_for_class_and_id") as mock_get_config:
                mock_get_config.return_value = sample_config_entity

                with patch.object(MinimalAgentInstanceDTO, "from_class_and_config") as mock_from:
                    expected_dto = Mock(spec=MinimalAgentInstanceDTO)
                    mock_from.return_value = expected_dto

                    result = await AgentService.get_minimal_agent_instance(
                        "TestAgent", "test_agent_1", mock_locale_handler
                    )

                    mock_get_class.assert_called_once()
                    mock_get_config.assert_called_once()
                    mock_from.assert_called_once_with(
                        sample_agent_class_entity, sample_config_entity, mock_locale_handler
                    )
                    assert result == expected_dto

    @pytest.mark.asyncio
    async def test_get_minimal_agent_instance_class_not_found(self, mock_locale_handler):
        """Test get_minimal_agent_instance when agent class not found."""
        with patch.object(AgentClassEntity, "get_by_agent_class") as mock_get_class:
            mock_get_class.return_value = None

            with pytest.raises(HTTPException) as exc_info:
                await AgentService.get_minimal_agent_instance("TestAgent", "nonexistent", mock_locale_handler)

            assert exc_info.value.status_code == 404
            assert "Agent class TestAgent not found" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_get_minimal_agent_instance_config_not_found(self, sample_agent_class_entity, mock_locale_handler):
        """Test get_minimal_agent_instance when agent config not found."""
        with patch.object(AgentClassEntity, "get_by_agent_class") as mock_get_class:
            mock_get_class.return_value = sample_agent_class_entity

            with patch.object(AgentConfigEntityDocument, "find_for_class_and_id") as mock_get_config:
                mock_get_config.return_value = None

                with pytest.raises(HTTPException) as exc_info:
                    await AgentService.get_minimal_agent_instance("TestAgent", "nonexistent", mock_locale_handler)

                assert exc_info.value.status_code == 404
                assert "Agent config TestAgent/nonexistent not found" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_get_agent_instance_success(
        self, sample_agent_class_entity, sample_config_entity, mock_locale_handler
    ):
        """Test get_agent_instance returns agent from database."""
        with patch.object(AgentClassEntity, "get_by_agent_class") as mock_get_class:
            mock_get_class.return_value = sample_agent_class_entity

            with patch.object(AgentConfigEntityDocument, "find_for_class_and_id") as mock_get_config:
                mock_get_config.return_value = sample_config_entity

                with patch.object(FullAgentInstanceDTO, "from_class_and_config") as mock_from:
                    expected_dto = Mock(spec=FullAgentInstanceDTO)
                    mock_from.return_value = expected_dto

                    result = await AgentService.get_agent_instance("TestAgent", "test_agent_1", mock_locale_handler)

                    mock_get_class.assert_called_once_with("TestAgent")
                    mock_get_config.assert_called_once_with("TestAgent", "test_agent_1")
                    mock_from.assert_called_once_with(
                        sample_agent_class_entity, sample_config_entity, mock_locale_handler, is_online=True
                    )
                    assert result == expected_dto

    @pytest.mark.asyncio
    async def test_get_agent_instance_class_not_found(self, mock_locale_handler):
        """Test get_agent_instance raises 404 when agent class not found in database."""
        with patch.object(AgentClassEntity, "get_by_agent_class") as mock_get_class:
            mock_get_class.return_value = None

            with pytest.raises(HTTPException) as exc_info:
                await AgentService.get_agent_instance("TestAgent", "nonexistent", mock_locale_handler)

            assert exc_info.value.status_code == 404
            assert "Agent class TestAgent not found" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_get_agent_instance_config_not_found(self, sample_agent_class_entity, mock_locale_handler):
        """Test get_agent_instance raises 404 when agent config not found in database."""
        with patch.object(AgentClassEntity, "get_by_agent_class") as mock_get_class:
            mock_get_class.return_value = sample_agent_class_entity

            with patch.object(AgentConfigEntityDocument, "find_for_class_and_id") as mock_get_config:
                mock_get_config.return_value = None

                with pytest.raises(HTTPException) as exc_info:
                    await AgentService.get_agent_instance("TestAgent", "nonexistent", mock_locale_handler)

                assert exc_info.value.status_code == 404
                assert "Agent instance TestAgent/nonexistent not found" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_get_all_agent_instances_success(
        self, sample_agent_class_entity, sample_config_entity, mock_locale_handler
    ):
        """Test get_all_agent_instances returns all agents from database."""
        with patch.object(AgentClassEntity, "get_all") as mock_get_all:
            mock_get_all.return_value = [sample_agent_class_entity]

            with patch.object(AgentConfigEntityDocument, "find_for_class") as mock_get_configs:
                mock_get_configs.return_value = [sample_config_entity]

                with patch.object(FullAgentInstanceDTO, "from_class_and_config") as mock_from:
                    agent_dto = Mock(spec=FullAgentInstanceDTO)
                    agent_dto.agent_id = "test_agent_1"
                    agent_dto.agent_class = "TestAgent"
                    mock_from.return_value = agent_dto

                    result = await AgentService.get_all_agent_instances(mock_locale_handler)

                    mock_get_all.assert_called_once()
                    assert len(result) == 1
                    assert agent_dto in result

    @pytest.mark.asyncio
    async def test_get_all_agent_instances_multiple(
        self, sample_agent_class_entity, sample_config_entity, mock_locale_handler
    ):
        """Test get_all_agent_instances returns multiple agents from database."""
        second_config = Mock()
        second_config.agent_class = "TestAgent"
        second_config.agent_id = "test_agent_2"

        with patch.object(AgentClassEntity, "get_all") as mock_get_all:
            mock_get_all.return_value = [sample_agent_class_entity]

            with patch.object(AgentConfigEntityDocument, "find_for_class") as mock_get_configs:
                mock_get_configs.return_value = [sample_config_entity, second_config]

                with patch.object(FullAgentInstanceDTO, "from_class_and_config") as mock_from:
                    first_dto = Mock(spec=FullAgentInstanceDTO)
                    first_dto.agent_id = "test_agent_1"
                    first_dto.agent_class = "TestAgent"
                    second_dto = Mock(spec=FullAgentInstanceDTO)
                    second_dto.agent_id = "test_agent_2"
                    second_dto.agent_class = "TestAgent"
                    mock_from.side_effect = [first_dto, second_dto]

                    result = await AgentService.get_all_agent_instances(mock_locale_handler)

                    mock_get_all.assert_called_once()
                    assert mock_from.call_count == 2

                    assert len(result) == 2
                    assert first_dto in result
                    assert second_dto in result

    @pytest.mark.asyncio
    async def test_get_all_agent_instances_skips_record_that_fails_to_build(
        self, sample_agent_class_entity, sample_config_entity, mock_locale_handler
    ):
        """A single instance whose DTO cannot be built must be skipped, not abort the whole sweep."""
        bad_config = Mock()
        bad_config.agent_class = "TestAgent"
        bad_config.agent_id = "bad_agent"

        with patch.object(AgentClassEntity, "get_all", return_value=[sample_agent_class_entity]):
            with patch.object(
                AgentConfigEntityDocument, "find_for_class", return_value=[sample_config_entity, bad_config]
            ):
                with patch.object(FullAgentInstanceDTO, "from_class_and_config") as mock_from:
                    good_dto = Mock(spec=FullAgentInstanceDTO)
                    mock_from.side_effect = [good_dto, ValueError("could not build DTO")]

                    result = await AgentService.get_all_agent_instances(mock_locale_handler)

        assert result == [good_dto]

    @pytest.mark.asyncio
    async def test_send_event_success(self, mock_nats, mock_user_identity):
        """Test send_event successfully sends event to agent."""
        mock_event = Mock(spec=UserMessageEvent)
        mock_thread = Mock()
        mock_thread.id = ObjectId()
        mock_external_distributor = Mock()
        mock_stop_event = Mock()

        with patch.object(ThreadEntity, "get_thread_by_id") as mock_get_thread:
            mock_get_thread.return_value = mock_thread

            with patch("swiss_ai_hub.api.routes.agent.agent_service.ChatService") as mock_chat_service:
                mock_resources = Mock()
                mock_resources.stop_event = mock_stop_event

                mock_chat_service.start_json_event_interaction = AsyncMock(return_value=mock_resources)
                mock_chat_service.wait_for_stop_then_drain = AsyncMock()

                thread_id = ObjectId()
                result = await AgentService._send_event(
                    nc=mock_nats,
                    external_agent_event_distributor=mock_external_distributor,
                    user=mock_user_identity,
                    input_event=mock_event,
                    agent_class="TestAgent",
                    agent_id="test_agent_1",
                    thread_id=thread_id,
                )

                mock_get_thread.assert_called_once_with(str(thread_id))
                mock_chat_service.start_json_event_interaction.assert_called_once()
                mock_chat_service.wait_for_stop_then_drain.assert_called_once_with(mock_resources)

                assert result == mock_stop_event

    @pytest.mark.asyncio
    async def test_send_event_creates_thread(self, mock_nats, mock_user_identity):
        """Test send_event creates new thread when thread_id is None."""
        mock_event = Mock(spec=UserMessageEvent)
        mock_thread = Mock()
        mock_thread.id = ObjectId()
        mock_external_distributor = Mock()
        mock_stop_event = Mock()

        with patch.object(ThreadEntity, "create_thread") as mock_create_thread:
            mock_create_thread.return_value = mock_thread

            with patch("swiss_ai_hub.api.routes.agent.agent_service.ChatService") as mock_chat_service:
                mock_resources = Mock()
                mock_resources.stop_event = mock_stop_event

                mock_chat_service.start_json_event_interaction = AsyncMock(return_value=mock_resources)
                mock_chat_service.wait_for_stop_then_drain = AsyncMock()

                result = await AgentService._send_event(
                    nc=mock_nats,
                    external_agent_event_distributor=mock_external_distributor,
                    user=mock_user_identity,
                    input_event=mock_event,
                    agent_class="TestAgent",
                    agent_id="test_agent_1",
                    thread_id=None,
                )

                mock_create_thread.assert_called_once()
                assert result == mock_stop_event

    @pytest.mark.asyncio
    async def test_get_agent_instance_threads_success(self, mock_locale_handler):
        """Test get_agent_instance_threads delegates to ThreadService."""
        mock_threads = [Mock(), Mock()]
        expected_total = 25

        with patch.object(ThreadService, "get_paginated_threads_for_agent") as mock_get_threads:
            mock_get_threads.return_value = (expected_total, mock_threads)

            total, threads = await AgentService.get_agent_instance_threads(
                agent_class="TestAgent",
                agent_id="test_agent_1",
                t=mock_locale_handler,
                page=2,
                page_size=10,
                user_id="user_123",
            )

            mock_get_threads.assert_called_once_with(
                "TestAgent",
                "test_agent_1",
                t=mock_locale_handler,
                page=2,
                page_size=10,
                user_id="user_123",
                token_scope=None,
            )

            assert total == expected_total
            assert threads == mock_threads

    @pytest.mark.asyncio
    async def test_get_agent_instance_database_exception(self, mock_locale_handler):
        """Test get_agent_instance handles database exceptions properly."""
        with patch.object(AgentClassEntity, "get_by_agent_class") as mock_get_class:
            mock_get_class.side_effect = Exception("Database error")

            with pytest.raises(Exception) as exc_info:
                await AgentService.get_agent_instance("TestAgent", "test_agent_1", mock_locale_handler)

            assert str(exc_info.value) == "Database error"


class TestInstanceAdminRoleName:
    """The per-instance role is named after the (globally unique) agent id: PascalCase + 'Admin'."""

    @pytest.mark.parametrize(
        ("agent_id", "expected"),
        [
            ("access-test", "AccessTestAdmin"),
            ("rag-agent-hr", "RagAgentHrAdmin"),
            ("demo_naming", "DemoNamingAdmin"),
            ("test_agent_1", "TestAgent1Admin"),
        ],
    )
    def test_derives_role_name_from_agent_id(self, agent_id: str, expected: str):
        assert AgentService._instance_admin_role_name(agent_id) == expected


_ADMIN_RULE = "aihub.admin.agent.TestAgent.test_agent_1"
_ROLE_NAME = "TestAgent1Admin"


@pytest.fixture
def creator_user():
    """A non-sysadmin user acting within a tenant whose ceiling does not cover the instance."""
    user = Mock(spec=UserIdentity)
    user.id = "user_123"
    user.acting_within_tenant = Mock()
    user.acting_within_tenant.id = "tenant_1"
    user.acting_within_tenant.access_rules = ["aihub.admin.agent.TestAgent"]
    return user


class TestGrantInstanceAccess:
    """Unit tests for the per-instance access grant on creation."""

    @pytest.mark.asyncio
    async def test_grants_tenant_rule_and_creator_role_when_not_covered(self, creator_user):
        config_entity = Mock(delete=AsyncMock())
        with (
            patch.object(AccessChecker, "rules_grant_admin_to_agent_instance", return_value=False) as mock_covered,
            patch.object(TenantMetadataEntity, "grant_access_rule") as mock_grant,
            patch.object(AgentService, "_ensure_instance_admin_role") as mock_ensure,
            patch.object(UserTenantRoleEntity, "add_roles") as mock_add_roles,
        ):
            await AgentService._grant_instance_access("TestAgent", "test_agent_1", creator_user, config_entity)

        mock_covered.assert_called_once_with(["aihub.admin.agent.TestAgent"], "TestAgent", "test_agent_1")
        mock_grant.assert_called_once_with("tenant_1", _ADMIN_RULE)
        mock_ensure.assert_called_once_with(_ROLE_NAME, _ADMIN_RULE, "tenant_1", "TestAgent", "test_agent_1")
        mock_add_roles.assert_called_once_with("user_123", "tenant_1", [_ROLE_NAME])
        config_entity.delete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_skips_tenant_grant_when_already_covered(self, creator_user):
        config_entity = Mock(delete=AsyncMock())
        with (
            patch.object(AccessChecker, "rules_grant_admin_to_agent_instance", return_value=True),
            patch.object(TenantMetadataEntity, "grant_access_rule") as mock_grant,
            patch.object(AgentService, "_ensure_instance_admin_role") as mock_ensure,
            patch.object(UserTenantRoleEntity, "add_roles") as mock_add_roles,
        ):
            await AgentService._grant_instance_access("TestAgent", "test_agent_1", creator_user, config_entity)

        mock_grant.assert_not_called()
        mock_ensure.assert_called_once()
        mock_add_roles.assert_called_once()

    @pytest.mark.asyncio
    async def test_rolls_back_and_raises_on_grant_failure(self, creator_user):
        config_entity = Mock(delete=AsyncMock())
        with (
            patch.object(AccessChecker, "rules_grant_admin_to_agent_instance", return_value=False),
            patch.object(TenantMetadataEntity, "grant_access_rule"),
            patch.object(AgentService, "_ensure_instance_admin_role"),
            patch.object(UserTenantRoleEntity, "add_roles", side_effect=RuntimeError("boom")),
            patch.object(TenantMetadataEntity, "revoke_access_rule_from_all_tenants") as mock_revoke,
            patch.object(RoleEntity, "delete_role_from_all_tenants") as mock_delete_role,
        ):
            with pytest.raises(HTTPException) as exc_info:
                await AgentService._grant_instance_access("TestAgent", "test_agent_1", creator_user, config_entity)

        assert exc_info.value.status_code == 500
        mock_revoke.assert_called_once_with([_ADMIN_RULE])
        mock_delete_role.assert_called_once_with(_ROLE_NAME)
        config_entity.delete.assert_awaited_once()

    @pytest.mark.parametrize(
        ("agent_class", "agent_id"), [("TestAgent", "x.>"), ("TestAgent", "*"), ("Test.Agent", "a")]
    )
    @pytest.mark.asyncio
    async def test_refuses_a_name_that_would_widen_the_granted_rule(
        self, creator_user, agent_class: str, agent_id: str
    ):
        config_entity = Mock(delete=AsyncMock())
        with (
            patch.object(TenantMetadataEntity, "grant_access_rule") as mock_grant,
            patch.object(AgentService, "_ensure_instance_admin_role") as mock_ensure,
            patch.object(UserTenantRoleEntity, "add_roles") as mock_add_roles,
        ):
            with pytest.raises(HTTPException) as exc_info:
                await AgentService._grant_instance_access(agent_class, agent_id, creator_user, config_entity)

        assert exc_info.value.status_code == 500
        mock_grant.assert_not_called()
        mock_ensure.assert_not_called()
        mock_add_roles.assert_not_called()
        config_entity.delete.assert_awaited_once()


_MODULE = "swiss_ai_hub.api.routes.agent.agent_service"


class TestCreateAgentInstanceGrantWiring:
    """create_agent_instance only grants when the creator acts within a tenant."""

    @staticmethod
    def _mock_create_dependencies(stack: ExitStack):
        class_entity = Mock()
        class_entity.agent_class = "TestAgent"
        class_entity.is_online_since.return_value = True
        class_entity.agent_config_specs.to_specs.return_value = ConfigSpecs(config_class="TestAgent")
        class_entity.form_elements = []
        config_entity = Mock()
        config_entity.insert = AsyncMock()
        grant = stack.enter_context(patch.object(AgentService, "_grant_instance_access"))
        stack.enter_context(patch(f"{_MODULE}.AgentClassEntity.get_by_agent_class", return_value=class_entity))
        stack.enter_context(patch(f"{_MODULE}.AccessChecker"))
        stack.enter_context(patch(f"{_MODULE}.ModelCreationService"))
        helper = stack.enter_context(patch(f"{_MODULE}.InstanceConfigHelper"))
        helper.validate_config_for_create = Mock()
        stack.enter_context(
            patch(f"{_MODULE}.ModelLimitValidator.reject_values_beyond_model_limits", AsyncMock(return_value=None))
        )
        config_auth = stack.enter_context(patch(f"{_MODULE}.ConfigAuthorizationService"))
        config_auth.validate_for_user_or_raise = AsyncMock()
        stack.enter_context(patch(f"{_MODULE}.FullAgentInstanceDTO"))
        config_doc = stack.enter_context(patch(f"{_MODULE}.AgentConfigEntityDocument"))
        config_doc.find_for_class_and_id = AsyncMock(return_value=None)
        config_doc.return_value = config_entity
        return grant, config_entity

    @pytest.mark.asyncio
    async def test_skips_grant_for_sysadmin_without_tenant(self):
        request = CreateAgentInstanceRequest(agent_id="demo", configuration={})
        user = Mock()
        user.acting_within_tenant = None

        with ExitStack() as stack:
            grant, _ = self._mock_create_dependencies(stack)
            await AgentService.create_agent_instance("TestAgent", request, Mock(spec=LocaleHandler), user=user)

        grant.assert_not_called()

    @pytest.mark.asyncio
    async def test_grants_when_acting_within_tenant(self):
        request = CreateAgentInstanceRequest(agent_id="demo", configuration={})
        user = Mock()
        user.acting_within_tenant = Mock()

        with ExitStack() as stack:
            grant, config_entity = self._mock_create_dependencies(stack)
            await AgentService.create_agent_instance("TestAgent", request, Mock(spec=LocaleHandler), user=user)

        grant.assert_called_once_with("TestAgent", "demo", user, config_entity)


class TestDeleteAgentInstanceCleanup:
    """Unit tests for per-instance access cleanup on deletion."""

    @pytest.mark.asyncio
    async def test_revokes_rules_and_deletes_role(self):
        config = Mock()
        config.delete = AsyncMock()
        with (
            patch.object(AgentConfigEntityDocument, "find_for_class_and_id", return_value=config),
            patch.object(ScheduleEntity, "delete_for_profile", new=AsyncMock()),
            patch.object(TenantMetadataEntity, "revoke_access_rule_from_all_tenants") as mock_revoke,
            patch.object(RoleEntity, "delete_role_from_all_tenants") as mock_delete_role,
        ):
            await AgentService.delete_agent_instance("TestAgent", "test_agent_1")

        config.delete.assert_awaited_once()
        mock_revoke.assert_called_once_with(["aihub.user.agent.TestAgent.test_agent_1", _ADMIN_RULE])
        mock_delete_role.assert_called_once_with(_ROLE_NAME)

    @pytest.mark.asyncio
    async def test_deletes_the_profiles_schedules_in_every_tenant(self):
        """Profiles belong to no tenant, so a schedule aimed at a deleted profile would otherwise fire at nothing."""
        config = Mock()
        config.delete = AsyncMock()
        with (
            patch.object(AgentConfigEntityDocument, "find_for_class_and_id", return_value=config),
            patch.object(ScheduleEntity, "delete_for_profile", new=AsyncMock()) as delete_schedules,
            patch.object(TenantMetadataEntity, "revoke_access_rule_from_all_tenants"),
            patch.object(RoleEntity, "delete_role_from_all_tenants"),
        ):
            await AgentService.delete_agent_instance("TestAgent", "test_agent_1")

        delete_schedules.assert_awaited_once_with("TestAgent", "test_agent_1")

    @pytest.mark.asyncio
    async def test_a_failed_schedule_cleanup_keeps_the_profile(self):
        """Schedules go first, so a failure there never leaves schedules aimed at a profile that is gone."""
        config = Mock()
        config.delete = AsyncMock()
        with (
            patch.object(AgentConfigEntityDocument, "find_for_class_and_id", return_value=config),
            patch.object(ScheduleEntity, "delete_for_profile", new=AsyncMock(side_effect=RuntimeError("Mongo down"))),
        ):
            with pytest.raises(RuntimeError):
                await AgentService.delete_agent_instance("TestAgent", "test_agent_1")

        config.delete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_missing_instance_raises_404_without_cleanup(self):
        with (
            patch.object(AgentConfigEntityDocument, "find_for_class_and_id", return_value=None),
            patch.object(TenantMetadataEntity, "revoke_access_rule_from_all_tenants") as mock_revoke,
            patch.object(RoleEntity, "delete_role_from_all_tenants") as mock_delete_role,
        ):
            with pytest.raises(HTTPException) as exc_info:
                await AgentService.delete_agent_instance("TestAgent", "missing")

        assert exc_info.value.status_code == 404
        mock_revoke.assert_not_called()
        mock_delete_role.assert_not_called()


class TestUpdateAgentInstanceLocksAgentId:
    """update_agent_instance keeps config_data['agent_id'] pinned to the immutable instance key."""

    @staticmethod
    def _mock_update_dependencies(stack: ExitStack, config_entity: Mock) -> None:
        class_entity = Mock()
        class_entity.agent_config_specs.to_specs.return_value = ConfigSpecs(config_class="TestAgent")
        class_entity.form = []
        class_entity.form_elements = []
        stack.enter_context(patch(f"{_MODULE}.AgentClassEntity.get_by_agent_class", return_value=class_entity))
        stack.enter_context(patch(f"{_MODULE}.AccessChecker"))
        stack.enter_context(patch(f"{_MODULE}.ModelCreationService"))
        config_auth = stack.enter_context(patch(f"{_MODULE}.ConfigAuthorizationService"))
        config_auth.validate_for_user_or_raise = AsyncMock()
        helper = stack.enter_context(patch(f"{_MODULE}.InstanceConfigHelper"))
        helper.validate_config_for_update = Mock()
        stack.enter_context(
            patch(f"{_MODULE}.ModelLimitValidator.reject_values_beyond_model_limits", AsyncMock(return_value=None))
        )
        helper.normalize_form_configuration.side_effect = lambda configuration: configuration
        helper.apply_metadata_to_document.side_effect = lambda _config_instance, document: document
        config_doc = stack.enter_context(patch(f"{_MODULE}.AgentConfigEntityDocument"))
        config_doc.find_for_class_and_id = AsyncMock(return_value=config_entity)

    @pytest.mark.asyncio
    async def test_form_cannot_change_agent_id(self):
        """A diverging agent_id in the submitted form must be overwritten with the URL key before saving."""
        config_entity = Mock()
        config_entity.save_changes = AsyncMock()

        with ExitStack() as stack:
            self._mock_update_dependencies(stack, config_entity)
            result = await AgentService.update_agent_instance(
                "TestAgent",
                "intructed_agent_02",
                {"agent_id": "instructed_agent_02", "system_prompt": "hi"},
                Mock(spec=LocaleHandler),
                user=Mock(),
            )

        assert config_entity.config_data["agent_id"] == "intructed_agent_02"
        assert result["agent_id"] == "intructed_agent_02"
        config_entity.save_changes.assert_awaited_once()


class TestAgentConfigDTOEmptyLocale:
    """Regression: an instance whose localized name/description is empty must build, not raise.

    This is the read-side resilience the fix guarantees — empty localized fields are legitimate
    data (every LocaleString locale is optional), so a required-str DTO field coerces to "".
    """

    def test_empty_locale_name_and_description_coerce_to_empty_string(self):
        class_entity = Mock()
        class_entity.form = None

        config_entity = Mock()
        config_entity.agent_id = "empty_locale_agent"
        config_entity.name = LocaleString()
        config_entity.description = LocaleString()
        config_entity.icon = "mage:robot"

        dto = AgentConfigDTO.from_class_and_config(class_entity, config_entity, LocaleHandler())

        assert dto.name == ""
        assert dto.description == ""


_EMPTY_SCOPE_CONFIG = {
    "retrievers": [{"vector_store": {"collection_name": "handbook", "index_namespaces": [], "all_namespaces": False}}]
}


class TestAgentSaveRejectsEmptyNamespaceScope:
    """#1836: the generated model drops the scope validator, so the save path must refuse what a run would abort on."""

    @staticmethod
    def _mock_save_dependencies(stack: ExitStack) -> tuple[Mock, AsyncMock]:
        class_entity = Mock()
        class_entity.agent_class = "RAGAgent"
        class_entity.is_online_since.return_value = True
        class_entity.agent_config_specs.to_specs.return_value = ConfigSpecs(config_class="RAGAgent")
        class_entity.form_elements = [
            Repeater(name="retrievers", children=[VectorStoreInput(label="Vector store", name="vector_store")])
        ]
        stack.enter_context(patch(f"{_MODULE}.AgentClassEntity.get_by_agent_class", return_value=class_entity))
        stack.enter_context(patch(f"{_MODULE}.ModelCreationService"))
        stack.enter_context(patch.object(InstanceConfigHelper, "validate_config_for_create"))
        stack.enter_context(patch.object(InstanceConfigHelper, "validate_config_for_update"))
        config_auth = stack.enter_context(patch(f"{_MODULE}.ConfigAuthorizationService"))
        config_auth.validate_for_user_or_raise = AsyncMock()
        config_doc = stack.enter_context(patch(f"{_MODULE}.AgentConfigEntityDocument"))
        config_doc.find_for_class_and_id = AsyncMock(return_value=None)
        return config_doc, config_auth.validate_for_user_or_raise

    @staticmethod
    def _assert_rejected(raised: pytest.ExceptionInfo[HTTPException]) -> None:
        assert raised.value.status_code == 400
        assert raised.value.detail == (
            "Configuration validation failed: retrievers.0.vector_store: "
            "Select at least one namespace to search, or enable all_namespaces."
        )

    @pytest.mark.asyncio
    async def test_create_is_rejected(self):
        request = CreateAgentInstanceRequest(agent_id="handbook", configuration=_EMPTY_SCOPE_CONFIG)

        with ExitStack() as stack:
            config_doc, authorize = self._mock_save_dependencies(stack)
            with pytest.raises(HTTPException) as raised:
                await AgentService.create_agent_instance("RAGAgent", request, LocaleHandler(locale="en"), user=Mock())

        self._assert_rejected(raised)
        authorize.assert_not_awaited()
        config_doc.return_value.insert.assert_not_called()

    @pytest.mark.asyncio
    async def test_update_is_rejected(self):
        with ExitStack() as stack:
            config_doc, authorize = self._mock_save_dependencies(stack)
            stored = Mock()
            config_doc.find_for_class_and_id.return_value = stored
            with pytest.raises(HTTPException) as raised:
                await AgentService.update_agent_instance(
                    "RAGAgent", "handbook", dict(_EMPTY_SCOPE_CONFIG), LocaleHandler(locale="en"), user=Mock()
                )

        self._assert_rejected(raised)
        authorize.assert_not_awaited()
        stored.save_changes.assert_not_called()


@pytest.mark.asyncio
async def test_a_streamed_answer_from_a_member_who_did_not_start_the_run_is_a_403_without_a_subscriber(
    mock_nats, mock_user_identity
):
    thread = Mock(id=ObjectId())
    request = ToolApprovalRequestEvent(
        question="Allow?",
        topic=AgentInstanceTopic(
            agent_class="TestAgent",
            agent_id="test_agent_1",
            thread_id=str(thread.id),
            display_id=str(ObjectId()),
            run_id=str(ObjectId()),
            event_type="control_event",
            event_name="ToolApprovalResponseEvent",
            event_id=str(ObjectId()),
        ),
        tool_call_id="c1",
        name="run_command",
        kind="function",
    )
    distributor = Mock(distribute_event=AsyncMock())

    with (
        patch.object(ThreadEntity, "get_thread_by_id", return_value=thread),
        patch.object(PersistedAgentEventEntity, "user_id_of_run", return_value="run-owner"),
        patch.object(AgentNCSubscriber, "for_thread_display_events") as for_thread,
        pytest.raises(HTTPException) as refused,
    ):
        await AgentService.send_agent_input_event_stream(
            nc=mock_nats,
            agent_class="TestAgent",
            agent_id="test_agent_1",
            input_event=ToolApprovalResponseEvent(response=True, request_event=request),
            external_agent_event_distributor=distributor,
            thread_id=thread.id,
            display_id=None,
            user=mock_user_identity,
        )

    assert refused.value.status_code == 403
    for_thread.assert_not_called()
    distributor.distribute_event.assert_not_called()


class TestInsertInstance:
    """The storing half of create, shared with the default assistant of a new tenant."""

    @staticmethod
    def _class_entity() -> Mock:
        class_entity = Mock()
        class_entity.agent_class = "UniversalAgent"
        class_entity.icon = "mdi:robot"
        class_entity.form_elements = []
        return class_entity

    @staticmethod
    def _config_instance() -> AgentConfig:
        return AgentConfig(
            agent_id="general-assistant-0123456789ab",
            name=LocaleString(en="General Assistant"),
            description=LocaleString(en="Everyday assistant"),
            icon="mdi:assistant",
        )

    @pytest.mark.asyncio
    async def test_a_default_assistant_is_stored_with_its_tenant(self):
        with patch(f"{_MODULE}.AgentConfigEntityDocument") as config_doc:
            config_doc.return_value.insert = AsyncMock()
            stored = await AgentService.insert_instance(
                self._class_entity(),
                "general-assistant-0123456789ab",
                {"agent_id": "general-assistant-0123456789ab"},
                self._config_instance(),
                default_for_tenant_id="acme",
            )

        stored.insert.assert_awaited_once()
        stored_fields = config_doc.call_args.kwargs
        assert stored_fields["default_for_tenant_id"] == "acme"
        assert stored_fields["agent_class"] == "UniversalAgent"
        assert stored_fields["agent_id"] == "general-assistant-0123456789ab"
        assert stored_fields["config_data"]["agent_class"] == "UniversalAgent"
        assert stored_fields["config_data"]["agent_id"] == "general-assistant-0123456789ab"

    @pytest.mark.asyncio
    async def test_a_profile_an_admin_creates_carries_no_tenant(self):
        with patch(f"{_MODULE}.AgentConfigEntityDocument") as config_doc:
            config_doc.return_value.insert = AsyncMock()
            await AgentService.insert_instance(self._class_entity(), "hr", {"agent_id": "hr"}, self._config_instance())

        assert config_doc.call_args.kwargs["default_for_tenant_id"] is None

    @pytest.mark.asyncio
    async def test_create_stores_no_default_marker(self):
        request = CreateAgentInstanceRequest(agent_id="demo", configuration={})
        user = Mock()
        user.acting_within_tenant = None

        with ExitStack() as stack:
            TestCreateAgentInstanceGrantWiring._mock_create_dependencies(stack)
            await AgentService.create_agent_instance("TestAgent", request, Mock(spec=LocaleHandler), user=user)
            stored_fields = agent_service_module.AgentConfigEntityDocument.call_args.kwargs

        assert stored_fields["default_for_tenant_id"] is None
