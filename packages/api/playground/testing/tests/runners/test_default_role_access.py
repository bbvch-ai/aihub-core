"""What the restrictive default roles open, checked under a wide ceiling and under a realistic fresh tenant's."""

import pytest
from scim2_models import Group
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiProvisioner
from swiss_ai_hub.core.routes.controller import Controller

from swiss_ai_hub.api.routes.access.access_controller import AccessController
from swiss_ai_hub.api.routes.access.default_tenant_access_rules_service import _UNCURATED_FAMILY_RULES
from swiss_ai_hub.api.routes.agent.agent_controller import AgentController
from swiss_ai_hub.api.routes.evaluation.dataset_controller import DatasetController
from swiss_ai_hub.api.routes.event.event_controller import EventController
from swiss_ai_hub.api.routes.file.file_controller import FileController
from swiss_ai_hub.api.routes.i18n.i18n_controller import I18nController
from swiss_ai_hub.api.routes.knowledge.knowledge_controller import KnowledgeController
from swiss_ai_hub.api.routes.memory.organization_memory_controller import OrganizationMemoryController
from swiss_ai_hub.api.routes.memory.user_memory_controller import UserMemoryController
from swiss_ai_hub.api.routes.model.model_controller import ModelController
from swiss_ai_hub.api.routes.my_account.my_account_controller import MyAccountController
from swiss_ai_hub.api.routes.notification.notification_controller import NotificationController
from swiss_ai_hub.api.routes.openai.openai_controller import OpenaiController
from swiss_ai_hub.api.routes.parsing.parsing_controller import ParsingController
from swiss_ai_hub.api.routes.process.process_controller import ProcessController
from swiss_ai_hub.api.routes.role.role_controller import RoleController
from swiss_ai_hub.api.routes.suite.suite_controller import SuiteController
from swiss_ai_hub.api.routes.thread.thread_controller import ThreadController
from swiss_ai_hub.api.routes.token.token_controller import TokenController
from swiss_ai_hub.api.routes.translation.translation_controller import TranslationController
from swiss_ai_hub.api.routes.user.user_controller import UserController
from swiss_ai_hub.api.routes.user_knowledge.user_knowledge_controller import UserKnowledgeController
from swiss_ai_hub.api.runners.lifetime.initialize_db import _DEFAULT_ROLE_DEFINITIONS


def _service(controller: type[Controller]) -> str:
    """The gate name the controller checks; it only reads the class name, so a renamed controller fails here."""
    return object.__new__(controller).service_name


def _rules(role_name: str) -> list[str]:
    return next(definition.access_rules for definition in _DEFAULT_ROLE_DEFINITIONS if definition.name == role_name)


MODEL_USER_SERVICES = [
    _service(controller)
    for controller in (
        OpenaiController,
        I18nController,
        TokenController,
        FileController,
        MyAccountController,
        NotificationController,
        SuiteController,
        TranslationController,
        EventController,
        AgentController,
    )
]
MODEL_USER_CLOSED_SERVICES = [
    _service(controller)
    for controller in (
        ThreadController,
        ModelController,
        KnowledgeController,
        ProcessController,
        UserKnowledgeController,
        DatasetController,
        ParsingController,
        UserMemoryController,
        OrganizationMemoryController,
        UserController,
        RoleController,
        AccessController,
    )
]
TENANT_USER_SERVICES = [
    *MODEL_USER_SERVICES,
    *(
        _service(controller)
        for controller in (
            ParsingController,
            UserMemoryController,
            OrganizationMemoryController,
            KnowledgeController,
            ThreadController,
            DatasetController,
            ModelController,
            UserKnowledgeController,
            ProcessController,
        )
    ),
]
ADMIN_ONLY_SERVICES = [_service(controller) for controller in (UserController, RoleController, AccessController)]

WIDE_CEILING = ["aihub.user.>", "aihub.admin.>"]
FRESH_TENANT_CEILING = [
    *_UNCURATED_FAMILY_RULES,
    "aihub.admin.agent.LLMWrappingAgent",
    "aihub.admin.agent.FewShotAgent",
    "aihub.admin.agent.RAGAgent",
    "aihub.admin.agent.RAGAgent.rag-1",
    "aihub.admin.agent.UniversalAgent",
    "aihub.admin.agent.UniversalAgent.uni-1",
    "aihub.user.model.text-generation.>",
    "aihub.user.model.embedding.>",
    "aihub.user.model.transcription.>",
    "aihub.admin.knowledge.hr",
    "aihub.admin.knowledge.hr.>",
    "aihub.admin.process.Onboarding.p-1",
]
CEILINGS = pytest.mark.parametrize("ceiling", [WIDE_CEILING, FRESH_TENANT_CEILING], ids=["wide", "fresh-tenant"])


def _checker(role_name: str, ceiling: list[str]) -> AccessChecker:
    return AccessChecker(user_access_rules=_rules(role_name), tenant_access_rules=ceiling)


class TestModelUser:
    @CEILINGS
    def test_opens_the_chat_services(self, ceiling: list[str]):
        checker = _checker("AIHubModelUser", ceiling)

        assert [service for service in MODEL_USER_SERVICES if not checker.has_access_to_service(service)] == []

    @CEILINGS
    def test_keeps_threads_models_knowledge_processes_parsing_memories_and_admin_services_closed(
        self, ceiling: list[str]
    ):
        checker = _checker("AIHubModelUser", ceiling)

        assert [service for service in MODEL_USER_CLOSED_SERVICES if checker.has_access_to_service(service)] == []

    @CEILINGS
    def test_reaches_chat_and_embedding_models_but_not_transcription(self, ceiling: list[str]):
        checker = _checker("AIHubModelUser", ceiling)

        assert checker.has_access_to_model("text-generation", "gemma-4-31B-it")
        assert checker.has_access_to_model("embedding", "bge-m3")
        assert not checker.has_access_to_model("transcription", "whisper-large-v3")

    @CEILINGS
    def test_sees_no_assistant_knowledge_database_or_process(self, ceiling: list[str]):
        checker = _checker("AIHubModelUser", ceiling)

        assert not checker.has_access_to_agent("RAGAgent", "rag-1")
        assert not checker.has_access_to_agent_class("RAGAgent")
        assert not checker.has_access_to_knowledge_database("hr")
        assert not checker.has_access_to_process("Onboarding", "p-1")

    @CEILINGS
    def test_is_refused_the_agent_instance_listing(self, ceiling: list[str]):
        """`/agents/instances` asks for any agent rule; the agent service gate alone must not satisfy it."""
        assert not _checker("AIHubModelUser", ceiling).has_access("aihub.user.agent.?>")

    @CEILINGS
    def test_has_no_memory_rules(self, ceiling: list[str]):
        """Plain model chats never use platform memory, and organization memory rules would allow deleting it all."""
        checker = _checker("AIHubModelUser", ceiling)

        assert not checker.has_access("aihub.user.memory.user")
        assert not checker.has_access("aihub.user.memory.organization")


class TestTenantUser:
    @CEILINGS
    def test_opens_every_tenant_service_but_the_admin_ones(self, ceiling: list[str]):
        checker = _checker("AIHubTenantUser", ceiling)

        assert [service for service in TENANT_USER_SERVICES if not checker.has_access_to_service(service)] == []
        assert [service for service in ADMIN_ONLY_SERVICES if checker.has_access_to_service(service)] == []

    @CEILINGS
    def test_reaches_standard_assistants_only(self, ceiling: list[str]):
        checker = _checker("AIHubTenantUser", ceiling)

        assert checker.has_access_to_agent("RAGAgent", "rag-1")
        assert not checker.has_access_to_agent("UniversalAgent", "uni-1")
        assert not checker.has_access_to_agent_class("UniversalAgent")

    def test_reaches_only_the_assistants_its_tenant_holds(self):
        assert not _checker("AIHubTenantUser", FRESH_TENANT_CEILING).has_access_to_agent("RAGAgent", "foreign-id")

    @CEILINGS
    def test_reaches_knowledge_processes_and_every_capability(self, ceiling: list[str]):
        checker = _checker("AIHubTenantUser", ceiling)

        assert checker.has_access_to_knowledge_database("hr")
        assert checker.has_access_to_all_knowledge_namespaces("hr")
        assert checker.has_access_to_process("Onboarding", "p-1")
        assert checker.has_access_to_model("transcription", "whisper-large-v3")
        assert checker.has_access("aihub.user.memory.user")
        assert checker.has_access("aihub.user.memory.organization")

    def test_reaches_only_the_knowledge_databases_its_tenant_holds(self):
        assert not _checker("AIHubTenantUser", FRESH_TENANT_CEILING).has_access_to_knowledge_database("other")


class TestKnowledgeAppVisibility:
    """The Admin UI offers the Knowledge Base app only to holders of a knowledge admin rule."""

    @CEILINGS
    @pytest.mark.parametrize("role_name", ["AIHubModelUser", "AIHubTenantUser", "AIHubKnowledgeUser", "AIHubUser"])
    def test_is_hidden_from_regular_roles(self, role_name: str, ceiling: list[str]):
        assert not _checker(role_name, ceiling).has_access(KnowledgeController.suite_visibility_permission)

    @CEILINGS
    @pytest.mark.parametrize("role_name", ["AIHubKnowledgeAdmin", "AIHubAdmin"])
    def test_is_offered_to_admin_roles(self, role_name: str, ceiling: list[str]):
        assert _checker(role_name, ceiling).has_access(KnowledgeController.suite_visibility_permission)

    @CEILINGS
    def test_tenant_user_with_knowledge_admin_passes_the_service_gate_and_the_visibility_rule(self, ceiling: list[str]):
        checker = AccessChecker(
            user_access_rules=[*_rules("AIHubTenantUser"), *_rules("AIHubKnowledgeAdmin")],
            tenant_access_rules=ceiling,
        )

        assert checker.has_access_to_service(_service(KnowledgeController))
        assert checker.has_access(KnowledgeController.suite_visibility_permission)

    @CEILINGS
    def test_knowledge_admin_alone_fails_the_service_gate(self, ceiling: list[str]):
        """AIHubKnowledgeAdmin holds no user rule, so it opens the app only together with a role holding the gate."""
        assert not _checker("AIHubKnowledgeAdmin", ceiling).has_access_to_service(_service(KnowledgeController))


class TestOpenWebuiGroupGrants:
    """Each role's `aihub:{tenant}:{role}` group sees in OpenWebUI exactly what its members could open."""

    MODEL_USER_GROUP = Group(id="g-model", display_name="aihub:T1:AIHubModelUser")
    TENANT_USER_GROUP = Group(id="g-tenant", display_name="aihub:T1:AIHubTenantUser")
    GROUPS = [MODEL_USER_GROUP, TENANT_USER_GROUP]
    TENANT_RULES = {"T1": FRESH_TENANT_CEILING}
    ROLE_RULES = {
        ("T1", "AIHubModelUser"): _rules("AIHubModelUser"),
        ("T1", "AIHubTenantUser"): _rules("AIHubTenantUser"),
    }

    @classmethod
    def _granted(cls, grants: list) -> set[str]:
        return {grant.principal_id for grant in grants}

    def test_both_groups_see_chat_models(self):
        grants = OpenWebuiProvisioner._compute_access_for_llm_model(
            "text-generation", "gemma-4-31B-it", self.GROUPS, self.TENANT_RULES, self.ROLE_RULES
        )

        assert self._granted(grants) == {"g-model", "g-tenant"}

    def test_only_the_tenant_user_group_sees_a_standard_assistant(self):
        grants = OpenWebuiProvisioner._compute_access_for_model(
            "RAGAgent", "rag-1", self.GROUPS, self.TENANT_RULES, self.ROLE_RULES
        )

        assert self._granted(grants) == {"g-tenant"}

    def test_no_group_sees_another_assistant_type(self):
        grants = OpenWebuiProvisioner._compute_access_for_model(
            "UniversalAgent", "uni-1", self.GROUPS, self.TENANT_RULES, self.ROLE_RULES
        )

        assert grants == []
