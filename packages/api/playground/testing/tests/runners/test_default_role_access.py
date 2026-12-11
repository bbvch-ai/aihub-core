"""What the demo default role opens, checked under a wide ceiling and under a realistic fresh tenant's."""

from unittest.mock import MagicMock, patch

import pytest
from scim2_models import Group
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.access.access_level import AccessLevel
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiProvisioner
from swiss_ai_hub.core.routes.controller import Controller

from swiss_ai_hub.api.i18n.api_locale_handler import ApiLocaleHandler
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
from swiss_ai_hub.api.routes.schedule.schedule_controller import ScheduleController
from swiss_ai_hub.api.routes.suite.suite_controller import SuiteController
from swiss_ai_hub.api.routes.suite.suite_service import SuiteService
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


TENANT_USER_SERVICES = [
    _service(controller)
    for controller in (
        OpenaiController,
        FileController,
        MyAccountController,
        NotificationController,
        SuiteController,
        EventController,
        AgentController,
        ThreadController,
        KnowledgeController,
        UserKnowledgeController,
        UserMemoryController,
    )
]
TENANT_USER_CLOSED_SERVICES = [
    _service(controller)
    for controller in (
        ModelController,
        ProcessController,
        DatasetController,
        ParsingController,
        OrganizationMemoryController,
        UserController,
        RoleController,
        ScheduleController,
        AccessController,
        TokenController,
        TranslationController,
        I18nController,
    )
]

DEFAULT_AGENT_ID = "general-assistant-0123456789ab"
WIDE_CEILING = ["aihub.user.>", "aihub.admin.>"]
FRESH_TENANT_CEILING = [
    *_UNCURATED_FAMILY_RULES,
    "aihub.admin.agent.LLMWrappingAgent",
    "aihub.admin.agent.FewShotAgent",
    "aihub.admin.agent.RAGAgent",
    "aihub.admin.agent.RAGAgent.rag-1",
    "aihub.admin.agent.UniversalAgent",
    "aihub.admin.agent.UniversalAgent.uni-1",
    f"aihub.admin.agent.UniversalAgent.{DEFAULT_AGENT_ID}",
    "aihub.user.model.text-generation.>",
    "aihub.user.model.embedding.>",
    "aihub.user.model.reranker.>",
    "aihub.user.model.image-generation.>",
    "aihub.user.model.transcription.>",
    "aihub.admin.knowledge.hr",
    "aihub.admin.knowledge.hr.>",
    "aihub.admin.process.Onboarding.p-1",
]
CEILINGS = pytest.mark.parametrize("ceiling", [WIDE_CEILING, FRESH_TENANT_CEILING], ids=["wide", "fresh-tenant"])

# The demo role as a new tenant stores it: the seeded rules plus the rule for that tenant's default assistant.
TENANT_USER_RULES_WITH_DEFAULT_AGENT = [
    *_rules("AIHubTenantUser"),
    AccessChecker.agent_instance_user_rule("UniversalAgent", DEFAULT_AGENT_ID),
]


def _checker(role_name: str, ceiling: list[str]) -> AccessChecker:
    return AccessChecker(user_access_rules=_rules(role_name), tenant_access_rules=ceiling)


def _tenant_user(ceiling: list[str], *extra_rules: str) -> AccessChecker:
    return AccessChecker(
        user_access_rules=[*TENANT_USER_RULES_WITH_DEFAULT_AGENT, *extra_rules], tenant_access_rules=ceiling
    )


def _menu(checker: AccessChecker) -> set[str]:
    """The services the Admin UI menu lists, as `SuiteService` builds it for this subject."""
    controllers = []
    for controller_class in (
        AgentController,
        DatasetController,
        KnowledgeController,
        ProcessController,
        ThreadController,
        UserKnowledgeController,
        UserMemoryController,
    ):
        controller = object.__new__(controller_class)
        controller.base_route = f"/{_service(controller_class)}"
        controller.additionally_required_permission = None
        controllers.append(controller)
    runner = MagicMock(controllers=controllers)
    with patch.object(AccessChecker, "from_user", return_value=checker):
        suite = SuiteService.get_suite(MagicMock(), runner, ApiLocaleHandler(locale="en"))
    return {service.path.removeprefix("/service/") for service in suite.services}


class TestTenantUser:
    @CEILINGS
    def test_opens_the_chat_services_and_the_reply_panels(self, ceiling: list[str]):
        checker = _tenant_user(ceiling)

        assert [service for service in TENANT_USER_SERVICES if not checker.has_access_to_service(service)] == []

    @CEILINGS
    def test_keeps_models_processes_datasets_parsing_tokens_and_admin_services_closed(self, ceiling: list[str]):
        checker = _tenant_user(ceiling)

        assert [service for service in TENANT_USER_CLOSED_SERVICES if checker.has_access_to_service(service)] == []

    @CEILINGS
    def test_reaches_its_own_memories_but_not_the_organisations(self, ceiling: list[str]):
        checker = _tenant_user(ceiling)

        assert checker.has_access("aihub.user.memory.user")
        assert not checker.has_access("aihub.user.memory.organization")

    @CEILINGS
    def test_lists_no_knowledge_database_until_one_is_granted(self, ceiling: list[str]):
        """The knowledge service gate opens the Sources panel; the database listing still needs a database rule."""
        assert not _tenant_user(ceiling).has_access("aihub.user.knowledge.?>")
        assert not _tenant_user(ceiling).has_access_to_knowledge_database("hr")
        assert _tenant_user(ceiling, "aihub.user.knowledge.hr").has_access("aihub.user.knowledge.?>")
        assert _tenant_user(ceiling, "aihub.user.knowledge.hr").has_access_to_knowledge_database("hr")

    @CEILINGS
    def test_sees_no_process(self, ceiling: list[str]):
        assert not _tenant_user(ceiling).has_access_to_process("Onboarding", "p-1")

    @CEILINGS
    def test_menu_offers_conversations_files_and_memories_but_no_admin_apps(self, ceiling: list[str]):
        assert _menu(_tenant_user(ceiling)) == {
            _service(ThreadController),
            _service(UserKnowledgeController),
            _service(UserMemoryController),
        }

    @CEILINGS
    @pytest.mark.parametrize(
        "litellm_name",
        [
            "text-generation/Kimi-K2.6",
            "text-generation/Ministral-3-14B-Instruct-2512",
            "text-generation/Qwen3.5-122B-A10B-FP8",
            "text-generation/gemma-4-31B-it",
            "embedding/bge-m3",
            "reranker/bge",
            "image-generation/flux",
            "transcription/whisper-large-v3",
        ],
    )
    def test_reaches_each_named_model(self, ceiling: list[str], litellm_name: str):
        capability, _, name = litellm_name.partition("/")

        assert _tenant_user(ceiling).has_access_to_model(capability, name)

    @CEILINGS
    @pytest.mark.parametrize(
        "litellm_name",
        [
            "text-generation/Apertus-70B-Instruct-2509",
            "text-generation/Qwen3-VL-30B-A3B-Instruct-FP8",
            "transcription/faster-whisper-large-v3",
            "transcription/whisper-large-v3-phoenix",
            "text-generation/Kimi-K2",
        ],
    )
    def test_reaches_no_other_model(self, ceiling: list[str], litellm_name: str):
        """GPU and k8s rosters name their models differently, so this role reaches none of them there."""
        capability, _, name = litellm_name.partition("/")

        assert not _tenant_user(ceiling).has_access_to_model(capability, name)

    def test_reaches_its_tenants_default_assistant_but_not_the_blueprint(self):
        checker = _tenant_user(FRESH_TENANT_CEILING)

        assert checker.has_access_to_agent("UniversalAgent", DEFAULT_AGENT_ID)
        assert not checker.has_access("aihub.admin.agent.UniversalAgent")
        assert not checker.has_access_to_agent_class("RAGAgent")

    @CEILINGS
    def test_reaches_no_other_assistant(self, ceiling: list[str]):
        checker = _tenant_user(ceiling)

        assert not checker.has_access_to_agent("UniversalAgent", "uni-1")
        assert not checker.has_access_to_agent("RAGAgent", "rag-1")

    def test_a_tenant_admin_administers_the_default_assistant(self):
        checker = AccessChecker(user_access_rules=_rules("AIHubAdmin"), tenant_access_rules=FRESH_TENANT_CEILING)

        assert checker.access_level_for_agent("UniversalAgent", DEFAULT_AGENT_ID) == AccessLevel.ACCESS_ADMIN

    def test_the_seeded_role_alone_reaches_no_assistant(self):
        """Without the per-tenant rule (an LCDM-pushed tenant, or a ceiling without Universal Agent) it reaches none."""
        checker = _checker("AIHubTenantUser", FRESH_TENANT_CEILING)

        assert not checker.has_access("aihub.user.agent.?>")


class TestKnowledgeAppVisibility:
    """The Admin UI offers the Knowledge Base app only to holders of a knowledge admin rule."""

    @CEILINGS
    @pytest.mark.parametrize("role_name", ["AIHubTenantUser", "AIHubKnowledgeUser", "AIHubUser"])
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

    USER_GROUP = Group(id="g-user", display_name="aihub:T1:AIHubUser")
    TENANT_USER_GROUP = Group(id="g-tenant", display_name="aihub:T1:AIHubTenantUser")
    GROUPS = [USER_GROUP, TENANT_USER_GROUP]
    TENANT_RULES = {"T1": FRESH_TENANT_CEILING}
    ROLE_RULES = {
        ("T1", "AIHubUser"): _rules("AIHubUser"),
        ("T1", "AIHubTenantUser"): TENANT_USER_RULES_WITH_DEFAULT_AGENT,
    }

    @classmethod
    def _granted(cls, grants: list) -> set[str]:
        return {grant.principal_id for grant in grants}

    def test_both_groups_see_a_named_chat_model(self):
        grants = OpenWebuiProvisioner._compute_access_for_llm_model(
            "text-generation", "gemma-4-31B-it", self.GROUPS, self.TENANT_RULES, self.ROLE_RULES
        )

        assert self._granted(grants) == {"g-user", "g-tenant"}

    def test_only_the_unrestricted_group_sees_an_unnamed_chat_model(self):
        grants = OpenWebuiProvisioner._compute_access_for_llm_model(
            "text-generation", "Qwen3-VL-30B-A3B-Instruct-FP8", self.GROUPS, self.TENANT_RULES, self.ROLE_RULES
        )

        assert self._granted(grants) == {"g-user"}

    def test_both_groups_see_the_default_assistant(self):
        grants = OpenWebuiProvisioner._compute_access_for_model(
            "UniversalAgent", DEFAULT_AGENT_ID, self.GROUPS, self.TENANT_RULES, self.ROLE_RULES
        )

        assert self._granted(grants) == {"g-user", "g-tenant"}

    def test_only_the_unrestricted_group_sees_another_assistant(self):
        grants = OpenWebuiProvisioner._compute_access_for_model(
            "RAGAgent", "rag-1", self.GROUPS, self.TENANT_RULES, self.ROLE_RULES
        )

        assert self._granted(grants) == {"g-user"}
