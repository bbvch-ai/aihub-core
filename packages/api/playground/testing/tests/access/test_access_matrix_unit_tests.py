"""Covers the sysadmin access matrix: which rows exist, the rule each checks, and how service gates shape a cell.

Each case evaluates one tenant's rules with the same ``AccessChecker`` calls enforcement makes, so a cell that
drifts from what the tenant can really do fails here.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.routing import APIRoute
from swiss_ai_hub.core.auth import AccessChecker, AccessLevel, KeycloakAdminService
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.persistence import TenantMetadataEntity
from swiss_ai_hub.core.routes.tenant_scoped_controller import TenantScopedController

from swiss_ai_hub.api.decorators.access_catalog import ACCESS_CATALOG_ENTRY_ATTRIBUTE, AccessCatalogEntryMeta
from swiss_ai_hub.api.i18n.api_locale_string import ApiLocaleString
from swiss_ai_hub.api.routes.access.access_capability_service import AccessCapabilityService
from swiss_ai_hub.api.routes.access.access_matrix_evaluator import AccessMatrixEvaluator
from swiss_ai_hub.api.routes.access.access_matrix_resource_catalog import AccessMatrixResourceCatalog
from swiss_ai_hub.api.routes.access.access_matrix_service import MAX_MATRIX_TENANTS, AccessMatrixService
from swiss_ai_hub.api.routes.access.access_resource_enumerator import AccessResourceEnumerator
from swiss_ai_hub.api.routes.access.access_resource_node import AccessResourceNode
from swiss_ai_hub.api.routes.access.dto.access_matrix_level import AccessMatrixLevel
from swiss_ai_hub.api.routes.access.dto.access_matrix_resource_type import AccessMatrixResourceType
from swiss_ai_hub.api.routes.access.dto.access_matrix_row import AccessMatrixRow
from swiss_ai_hub.api.routes.knowledge.dto.database_names_dto import DatabaseNamesDTO

_AGENT = "swiss_ai_hub.api.routes.agent.agent_service.AgentService"
_PROCESS = "swiss_ai_hub.api.routes.process.process_service.ProcessService"
_KNOWLEDGE = "swiss_ai_hub.api.routes.knowledge.knowledge_service.KnowledgeService"
_SETTINGS = "swiss_ai_hub.api.routes.access.access_matrix_resource_catalog.OpenWebuiSettings"
_ROSTER = {"text-generation": ["Kimi-K2.6", "Apertus-70B"], "embedding": ["bge-m3"]}
_OPS = "api.access.capabilities.ops"


def _settings() -> SimpleNamespace:
    return SimpleNamespace(CONVERSATION_METADATA_MODEL="text-generation/Kimi-K2.6")


def _words(path: str, part: str = "label") -> str:
    return LocaleHandler("en").extract(ApiLocaleString.from_i18n_path(f"{_OPS}.{path}.{part}"))


class _FakeRoute(APIRoute):
    def __init__(self, template: str, cap_key: str | None = None):
        def _dependency():
            return template

        self.dependant = SimpleNamespace(call=_dependency, dependencies=[])
        if cap_key:
            setattr(self, ACCESS_CATALOG_ENTRY_ATTRIBUTE, AccessCatalogEntryMeta.from_i18n_path(cap_key))


def _controller(name: str, cls_name: str, routes: list[tuple[str, str | None]]) -> TenantScopedController:
    controller = type(cls_name, (TenantScopedController,), {"name": name})
    instance = controller.__new__(controller)
    instance.router = SimpleNamespace(routes=[_FakeRoute(tmpl, cap_key) for tmpl, cap_key in routes])
    return instance


_AGENT_ROUTES = [
    ("aihub.user.?>", None),
    ("aihub.user.agent.?>", f"{_OPS}.agent.see"),
    ("aihub.user.agent.{agent_class}.?>", f"{_OPS}.agent.see_class"),
    ("aihub.admin.agent.{agent_class}", f"{_OPS}.agent.create"),
    ("aihub.user.agent.{agent_class}.{agent_id}", f"{_OPS}.agent.use"),
    ("aihub.admin.agent.{agent_class}.{agent_id}", f"{_OPS}.agent.manage"),
]
_PROCESS_ROUTES = [
    ("aihub.user.process.?>", f"{_OPS}.process.see"),
    ("aihub.admin.process", f"{_OPS}.process.create"),
    ("aihub.user.process.{process_class}.{process_id}", f"{_OPS}.process.use"),
    ("aihub.admin.process.{process_class}.{process_id}", f"{_OPS}.process.manage"),
]
_KNOWLEDGE_ROUTES = [
    ("aihub.user.knowledge.?>", f"{_OPS}.knowledge.see"),
    ("aihub.admin.knowledge", f"{_OPS}.knowledge.create"),
    ("aihub.admin.knowledge.{database}", f"{_OPS}.knowledge.manage_database"),
    ("aihub.user.knowledge.{database}.{namespace}", f"{_OPS}.knowledge.use"),
    ("aihub.admin.knowledge.{database}.{namespace}", f"{_OPS}.knowledge.manage"),
]


def _agent_controller() -> TenantScopedController:
    return _controller("AI Assistants", "AgentController", _AGENT_ROUTES)


def _openai_controller() -> TenantScopedController:
    return _controller("OpenAI", "OpenaiController", [("aihub.user.?>", None)])


def _model_controller() -> TenantScopedController:
    return _controller("Models", "ModelController", [("aihub.user.?>", None)])


def _controllers(*, openai: bool = True, model: bool = True) -> list[TenantScopedController]:
    controllers = [
        _agent_controller(),
        _controller("Processes", "ProcessController", _PROCESS_ROUTES),
        _controller("Knowledge", "KnowledgeController", _KNOWLEDGE_ROUTES),
        _controller("Files", "FileController", [("aihub.user.?>", None)]),
        _controller("Memory", "UserMemoryController", [("aihub.user.memory.user", f"{_OPS}.memory.personal")]),
        _controller("Roles", "RoleController", [("aihub.admin.service.role", None)]),
    ]
    if openai:
        controllers.append(_openai_controller())
    if model:
        controllers.append(_model_controller())
    return controllers


class _AgentService:
    classes = [("WeatherAgent", "Weather Agent")]
    instances = [("WeatherAgent", "inst1", "Prod Weather", True), ("WeatherAgent", "inst2", "Test Weather", False)]

    @classmethod
    async def get_agent_classes(cls, t):
        return [
            SimpleNamespace(agent_class=value, name=LocaleString(en=label), icon="mage:robot")
            for value, label in cls.classes
        ]

    @classmethod
    async def get_agent_instance_summaries(cls, t):
        return [
            SimpleNamespace(agent_class=c, agent_id=i, name=label, is_conversational=conversational)
            for c, i, label, conversational in cls.instances
        ]


class _ProcessService:
    @staticmethod
    async def get_process_classes(t):
        return [SimpleNamespace(process_class="Onboarding", name=LocaleString(en="Onboarding"), icon="mage:broadcast")]

    @staticmethod
    async def get_all_process_instances(t):
        return [
            SimpleNamespace(
                process_class="Onboarding", process_id="run1", process_config=SimpleNamespace(name="Q3 Onboarding")
            )
        ]


class _KnowledgeService:
    namespaces = [("hr", "HR Policies"), ("finance", "Finance")]

    @classmethod
    def get_database_names(cls, t):
        return [
            DatabaseNamesDTO(name="corp", display_name="Corporate Wiki", namespace_display_names=dict(cls.namespaces))
        ]


async def _roster() -> dict[str, list[str]]:
    return _ROSTER


async def _build(controllers=None, agent_service=_AgentService, knowledge_service=_KnowledgeService, roster=_roster):
    runner = SimpleNamespace(controllers=_controllers() if controllers is None else controllers)
    with (
        patch(_AGENT, agent_service),
        patch(_PROCESS, _ProcessService),
        patch(_KNOWLEDGE, knowledge_service),
        patch(_SETTINGS, _settings),
        patch.object(AccessCapabilityService, "available_models_by_capability", roster),
    ):
        return await AccessMatrixResourceCatalog.build(runner, LocaleHandler("en"))


async def _rows(rules: list[str], **build_kwargs) -> dict[str, AccessMatrixRow]:
    resources, _ = await _build(**build_kwargs)
    rows = AccessMatrixEvaluator.evaluate(resources, {"t": AccessChecker(rules, rules)})
    return {row.key: row for row in rows}


def _level(rows: dict[str, AccessMatrixRow], key: str) -> AccessMatrixLevel:
    return rows[key].cells["t"].level


@pytest.mark.asyncio
async def test_a_full_admin_tenant_is_admin_except_where_no_route_acts_on_admin():
    rows = await _rows(["aihub.admin.>"])

    for key in (
        "agent:WeatherAgent",
        "agent:WeatherAgent:inst1",
        "knowledge:corp",
        "knowledge:corp:hr",
        "process:Onboarding:run1",
        "service:role",
    ):
        assert _level(rows, key) is AccessMatrixLevel.ADMIN, key
    assert _level(rows, "model:text-generation:Kimi-K2.6") is AccessMatrixLevel.USER
    assert _level(rows, "service:usermemory") is AccessMatrixLevel.USER


@pytest.mark.asyncio
async def test_a_capability_wildcard_grants_its_models_through_the_openai_gate():
    rows = await _rows(["aihub.user.model.text-generation.>", "aihub.user.service.openai"])

    kimi = rows["model:text-generation:Kimi-K2.6"]
    assert kimi.label == "Kimi-K2.6" and kimi.rule.endswith("Kimi-K2_6")
    assert _level(rows, "model:text-generation:Kimi-K2.6") is AccessMatrixLevel.USER
    assert _level(rows, "model:text-generation:Apertus-70B") is AccessMatrixLevel.USER
    assert _level(rows, "model:embedding:bge-m3") is AccessMatrixLevel.NONE


@pytest.mark.asyncio
async def test_one_profile_shows_its_class_without_the_right_to_create():
    rows = await _rows(["aihub.admin.agent.WeatherAgent.inst1", "aihub.user.service.agent"])

    assert _level(rows, "agent:WeatherAgent:inst1") is AccessMatrixLevel.ADMIN
    assert _level(rows, "agent:WeatherAgent:inst2") is AccessMatrixLevel.NONE
    assert _level(rows, "agent:WeatherAgent") is AccessMatrixLevel.USER


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("class_rules", "class_level"),
    [
        (["aihub.admin.agent.WeatherAgent"], AccessMatrixLevel.ADMIN),
        (["aihub.user.agent.WeatherAgent"], AccessMatrixLevel.USER),
        ([], AccessMatrixLevel.NONE),
    ],
)
async def test_the_bare_class_rule_decides_the_class_and_reaches_no_profile(class_rules, class_level):
    rows = await _rows([*class_rules, "aihub.user.service.agent"])

    assert _level(rows, "agent:WeatherAgent") is class_level
    assert _level(rows, "agent:WeatherAgent:inst1") is AccessMatrixLevel.NONE
    assert _level(rows, "agent:WeatherAgent:inst2") is AccessMatrixLevel.NONE


@pytest.mark.asyncio
async def test_the_legacy_class_wildcard_reaches_every_profile_but_cannot_create():
    rows = await _rows(["aihub.admin.agent.WeatherAgent.>", "aihub.user.service.agent"])

    assert _level(rows, "agent:WeatherAgent") is AccessMatrixLevel.USER
    assert _level(rows, "agent:WeatherAgent:inst1") is AccessMatrixLevel.ADMIN
    assert _level(rows, "agent:WeatherAgent:inst2") is AccessMatrixLevel.ADMIN


@pytest.mark.asyncio
async def test_a_namespace_grant_leaves_the_database_row_at_none():
    rows = await _rows(["aihub.user.knowledge.corp.hr", "aihub.user.service.knowledge"])

    assert _level(rows, "knowledge:corp:hr") is AccessMatrixLevel.USER
    assert _level(rows, "knowledge:corp:finance") is AccessMatrixLevel.NONE
    assert _level(rows, "knowledge:corp") is AccessMatrixLevel.NONE


@pytest.mark.asyncio
async def test_a_whole_database_grant_is_admin_on_database_and_namespaces():
    rows = await _rows(["aihub.admin.knowledge.corp", "aihub.admin.knowledge.corp.>", "aihub.admin.service.knowledge"])

    assert _level(rows, "knowledge:corp") is AccessMatrixLevel.ADMIN
    assert _level(rows, "knowledge:corp:hr") is AccessMatrixLevel.ADMIN
    assert _level(rows, "knowledge:corp:finance") is AccessMatrixLevel.ADMIN


@pytest.mark.asyncio
async def test_the_database_row_checks_only_the_admin_rule_like_the_grant_views_manage():
    rows = await _rows(["aihub.admin.knowledge.corp", "aihub.admin.service.knowledge"])

    database = rows["knowledge:corp"]
    assert database.rule == "aihub.admin.knowledge.corp" and database.user_capability is None
    assert _level(rows, "knowledge:corp") is AccessMatrixLevel.ADMIN
    assert _level(rows, "knowledge:corp:hr") is AccessMatrixLevel.NONE


@pytest.mark.asyncio
async def test_the_bare_database_user_rule_opens_nothing_so_the_database_row_stays_none():
    rows = await _rows(["aihub.user.knowledge.corp", "aihub.user.service.knowledge"])

    cell = rows["knowledge:corp"].cells["t"]
    assert cell.level is AccessMatrixLevel.NONE and cell.rule_level is AccessMatrixLevel.NONE
    assert _level(rows, "knowledge:corp:hr") is AccessMatrixLevel.NONE


@pytest.mark.asyncio
async def test_every_folder_for_reading_leaves_the_database_row_at_none():
    rows = await _rows(["aihub.user.knowledge.corp.*", "aihub.user.service.knowledge"])

    assert _level(rows, "knowledge:corp") is AccessMatrixLevel.NONE
    assert _level(rows, "knowledge:corp:hr") is AccessMatrixLevel.USER
    assert _level(rows, "knowledge:corp:finance") is AccessMatrixLevel.USER


@pytest.mark.asyncio
async def test_a_closed_knowledge_gate_blocks_managing_the_database():
    rows = await _rows(["aihub.admin.knowledge.corp"])

    cell = rows["knowledge:corp"].cells["t"]
    assert cell.level is AccessMatrixLevel.NONE
    assert cell.rule_level is AccessMatrixLevel.ADMIN
    assert cell.closed_gates == ["knowledge"]


@pytest.mark.asyncio
async def test_closed_gates_empty_the_cell_and_are_named():
    rows = await _rows(["aihub.admin.agent.>"])

    instance = rows["agent:WeatherAgent:inst1"].cells["t"]
    assert instance.level is AccessMatrixLevel.NONE
    assert instance.rule_level is AccessMatrixLevel.ADMIN
    assert instance.closed_gates == ["agent", "openai"]
    assert rows["agent:WeatherAgent"].cells["t"].closed_gates == ["agent"]
    assert _level(rows, "service:agent") is AccessMatrixLevel.NONE


@pytest.mark.asyncio
async def test_a_conversational_profile_is_usable_through_the_openai_gate_alone():
    rows = await _rows(["aihub.user.service.openai", "aihub.user.agent.WeatherAgent.inst1"])

    cell = rows["agent:WeatherAgent:inst1"].cells["t"]
    assert cell.level is AccessMatrixLevel.USER and cell.closed_gates == []


@pytest.mark.asyncio
async def test_the_openai_gate_does_not_reach_a_non_conversational_profile():
    rows = await _rows(["aihub.user.service.openai", "aihub.user.agent.WeatherAgent.>"])

    assert rows["agent:WeatherAgent:inst2"].user_gates == ["agent"]
    cell = rows["agent:WeatherAgent:inst2"].cells["t"]
    assert cell.level is AccessMatrixLevel.NONE and cell.closed_gates == ["agent"]
    assert _level(rows, "agent:WeatherAgent:inst1") is AccessMatrixLevel.USER


@pytest.mark.asyncio
async def test_the_openai_gate_limits_an_admin_profile_to_user():
    rows = await _rows(["aihub.user.service.openai", "aihub.admin.agent.WeatherAgent.inst1"])

    cell = rows["agent:WeatherAgent:inst1"].cells["t"]
    assert cell.level is AccessMatrixLevel.USER
    assert cell.rule_level is AccessMatrixLevel.ADMIN
    assert cell.closed_gates == ["agent"]


@pytest.mark.asyncio
async def test_a_user_gate_does_not_cap_admin_through_its_own_controller():
    rows = await _rows(["aihub.user.service.agent", "aihub.admin.agent.WeatherAgent"])

    assert _level(rows, "agent:WeatherAgent") is AccessMatrixLevel.ADMIN


@pytest.mark.asyncio
async def test_a_namespace_is_usable_through_the_file_gate():
    rows = await _rows(["aihub.user.service.file", "aihub.user.knowledge.corp.hr"])

    assert _level(rows, "knowledge:corp:hr") is AccessMatrixLevel.USER


@pytest.mark.asyncio
async def test_an_open_agent_gate_does_not_open_a_folder():
    """Agents read the folders their profile lists without any service gate, but no user opens a folder through
    them, so the folder cell shows what users can do: blocked by the knowledge and file gates."""
    rows = await _rows(["aihub.user.service.agent", "aihub.user.agent.WeatherAgent.>", "aihub.user.knowledge.corp.hr"])

    cell = rows["knowledge:corp:hr"].cells["t"]
    assert cell.level is AccessMatrixLevel.NONE
    assert cell.rule_level is AccessMatrixLevel.USER
    assert cell.closed_gates == ["knowledge", "file"]


@pytest.mark.asyncio
async def test_the_model_picker_gate_does_not_make_a_model_callable():
    rows = await _rows(["aihub.user.service.model", "aihub.user.model.>"])

    cell = rows["model:embedding:bge-m3"].cells["t"]
    assert cell.level is AccessMatrixLevel.NONE and cell.closed_gates == ["openai"]


@pytest.mark.asyncio
async def test_gates_of_unmounted_controllers_are_dropped():
    rows = await _rows(["aihub.user.model.>"], controllers=_controllers(openai=False, model=False))

    assert rows["agent:WeatherAgent:inst1"].user_gates == ["agent"]
    assert rows["model:embedding:bge-m3"].user_gates == []
    assert _level(rows, "model:embedding:bge-m3") is AccessMatrixLevel.USER


@pytest.mark.asyncio
async def test_a_user_form_capability_stops_at_user_under_full_admin():
    rows = await _rows(["aihub.admin.>"])

    memory = next(row for row in rows.values() if row.rule == "aihub.user.memory.user")
    assert memory.parent_key == "service:usermemory" and memory.depth == 1
    assert memory.description == _words("memory.personal", "description")
    assert memory.cells["t"].level is AccessMatrixLevel.USER


@pytest.mark.asyncio
async def test_a_service_row_shows_admin_only_where_admin_service_routes_exist():
    rows = await _rows(["aihub.admin.service.>"])

    assert _level(rows, "service:role") is AccessMatrixLevel.ADMIN
    assert _level(rows, "service:agent") is AccessMatrixLevel.USER


@pytest.mark.asyncio
async def test_process_classes_are_headers_and_creation_is_a_service_capability():
    rows = await _rows(["aihub.admin.process", "aihub.admin.service.process"])

    assert rows["process:Onboarding"].rule is None and rows["process:Onboarding"].cells == {}
    assert _level(rows, "service:process:aihub.admin.process") is AccessMatrixLevel.ADMIN


class _UnaddressableAgentService(_AgentService):
    classes = [("Bad.Class", "Bad class")]
    instances = [("Bad.Class", "x", "X", True)]


class _UnaddressableKnowledgeService(_KnowledgeService):
    namespaces = [("a.b", "Dotted")]


@pytest.mark.asyncio
async def test_resources_that_cannot_be_named_in_a_rule_are_listed_without_cells():
    rows = await _rows(
        ["aihub.admin.>"], agent_service=_UnaddressableAgentService, knowledge_service=_UnaddressableKnowledgeService
    )

    for key in ("knowledge:corp:a.b", "agent:Bad.Class", "agent:Bad.Class:x"):
        assert rows[key].unaddressable and rows[key].rule is None and rows[key].cells == {}, key
    assert not rows["knowledge:corp"].unaddressable


@pytest.mark.asyncio
async def test_a_model_gateway_outage_leaves_out_only_the_models():
    async def _down() -> dict[str, list[str]]:
        raise httpx.ConnectError("connection refused")

    resources, unavailable = await _build(roster=_down)

    assert unavailable == [AccessMatrixResourceType.MODEL]
    assert not any(resource.type is AccessMatrixResourceType.MODEL for resource in resources)
    assert any(resource.key == "agent:WeatherAgent:inst1" for resource in resources)


def _entities(*entities: tuple[str, str, list[str]]) -> SimpleNamespace:
    items = [SimpleNamespace(id=i, name=name, access_rules=rules) for i, name, rules in entities]
    return SimpleNamespace(only=lambda *fields: items)


async def _tenant_matrix(objects: SimpleNamespace, existing: set[str], tenant_ids: list[str] | None = None):
    runner = SimpleNamespace(controllers=_controllers())
    with (
        patch(_AGENT, _AgentService),
        patch(_PROCESS, _ProcessService),
        patch(_KNOWLEDGE, _KnowledgeService),
        patch(_SETTINGS, _settings),
        patch.object(AccessCapabilityService, "available_models_by_capability", _roster),
        patch.object(TenantMetadataEntity, "objects", objects),
        patch.object(KeycloakAdminService, "filter_existing_tenant_ids", AsyncMock(return_value=existing)),
    ):
        return await AccessMatrixService.build_tenant_matrix(runner, LocaleHandler("en"), tenant_ids)


@pytest.mark.asyncio
async def test_only_active_tenants_become_columns_sorted_by_name():
    objects = _entities(("b", "beta", ["aihub.admin.>"]), ("a", "Alpha", []), ("orphan", "Orphan", ["aihub.admin.>"]))

    response = await _tenant_matrix(objects, {"a", "b"})

    assert [tenant.id for tenant in response.tenants] == ["a", "b"]
    assert all(set(row.cells) == {"a", "b"} for row in response.rows if row.cells)


def _numbered_tenants(count: int) -> SimpleNamespace:
    return _entities(*((f"t{index:02}", f"Tenant {index:02}", []) for index in range(count)))


@pytest.mark.asyncio
async def test_without_a_selection_the_first_tenants_by_name_are_evaluated():
    objects = _numbered_tenants(MAX_MATRIX_TENANTS + 3)

    response = await _tenant_matrix(objects, {f"t{index:02}" for index in range(MAX_MATRIX_TENANTS + 3)})

    assert [tenant.id for tenant in response.tenants] == [f"t{index:02}" for index in range(MAX_MATRIX_TENANTS)]
    assert response.max_tenants == MAX_MATRIX_TENANTS
    assert all(len(row.cells) == MAX_MATRIX_TENANTS for row in response.rows if row.cells)


@pytest.mark.asyncio
async def test_only_the_selected_active_tenants_are_evaluated_in_name_order():
    objects = _entities(("b", "beta", []), ("a", "Alpha", []), ("c", "Gamma", []), ("orphan", "Orphan", []))

    response = await _tenant_matrix(objects, {"a", "b", "c"}, tenant_ids=["c", "a", "orphan", "unknown"])

    assert [tenant.id for tenant in response.tenants] == ["a", "c"]
    assert all(set(row.cells) == {"a", "c"} for row in response.rows if row.cells)


@pytest.mark.asyncio
async def test_a_tenant_is_never_evaluated_as_a_sysadmin():
    response = await _tenant_matrix(_entities(("a", "Alpha", [])), {"a"})

    assert all(row.cells["a"].level is AccessMatrixLevel.NONE for row in response.rows if row.cells)


@pytest.mark.parametrize("family", list(AccessResourceEnumerator.resolvers()))
def test_every_resolvable_family_has_a_rule(family: str):
    node = AccessResourceNode(value="Cls", label="Cls")

    AccessMatrixResourceCatalog._class_row(family, node, (None, None))
    AccessMatrixResourceCatalog._instance_rule(family, "Cls", "inst")


def test_an_unknown_family_fails_loudly():
    node = AccessResourceNode(value="Cls", label="Cls")

    with pytest.raises(ValueError):
        AccessMatrixResourceCatalog._class_row("report", node, (None, None))
    with pytest.raises(ValueError):
        AccessMatrixResourceCatalog._instance_rule("report", "Cls", "inst")


def test_matrix_levels_map_and_order_like_access_levels():
    assert [AccessMatrixLevel.from_access_level(level) for level in AccessLevel] == [
        AccessMatrixLevel.NONE,
        AccessMatrixLevel.USER,
        AccessMatrixLevel.ADMIN,
    ]
    assert AccessMatrixLevel.NONE.rank < AccessMatrixLevel.USER.rank < AccessMatrixLevel.ADMIN.rank
    assert AccessMatrixEvaluator._capped(AccessMatrixLevel.ADMIN, AccessMatrixLevel.USER) is AccessMatrixLevel.USER
    assert AccessMatrixEvaluator._capped(AccessMatrixLevel.NONE, AccessMatrixLevel.USER) is AccessMatrixLevel.NONE


@pytest.mark.asyncio
async def test_rows_follow_service_sections_with_each_subtree_right_after_its_parent():
    resources, _ = await _build()

    top_level = [resource for resource in resources if resource.parent_key is None]
    assert all(resource.type is AccessMatrixResourceType.SERVICE and resource.depth == 0 for resource in top_level)
    assert [resource.label.lower() for resource in top_level] == sorted(
        resource.label.lower() for resource in top_level
    )
    by_key = {resource.key: resource for resource in resources}
    keys = [resource.key for resource in resources]

    def descends_from(resource, ancestor_key: str) -> bool:
        while resource.parent_key is not None:
            if resource.parent_key == ancestor_key:
                return True
            resource = by_key[resource.parent_key]
        return False

    for index, resource in enumerate(resources):
        if resource.parent_key is None:
            continue
        parent_index = keys.index(resource.parent_key)
        assert parent_index < index
        assert resource.depth == by_key[resource.parent_key].depth + 1
        assert all(descends_from(between, resource.parent_key) for between in resources[parent_index + 1 : index])


@pytest.mark.asyncio
async def test_resource_families_nest_under_their_own_service():
    resources, _ = await _build()
    rows = {resource.key: resource for resource in resources}

    for key, parent_key in (
        ("agent:WeatherAgent", "service:agent"),
        ("process:Onboarding", "service:process"),
        ("knowledge:corp", "service:knowledge"),
        ("model:text-generation", "service:model"),
    ):
        assert (rows[key].parent_key, rows[key].depth) == (parent_key, 1), key
    for key, parent_key in (
        ("agent:WeatherAgent:inst1", "agent:WeatherAgent"),
        ("knowledge:corp:hr", "knowledge:corp"),
        ("model:text-generation:Kimi-K2.6", "model:text-generation"),
    ):
        assert (rows[key].parent_key, rows[key].depth) == (parent_key, 2), key


@pytest.mark.asyncio
async def test_a_family_without_its_service_stays_top_level():
    resources, _ = await _build(controllers=_controllers(model=False))
    rows = {resource.key: resource for resource in resources}

    assert (rows["model:text-generation"].parent_key, rows["model:text-generation"].depth) == (None, 0)
    assert rows["model:text-generation:Kimi-K2.6"].depth == 1
    assert rows["model:text-generation:Kimi-K2.6"].user_gates == ["openai"]


@pytest.mark.asyncio
async def test_rows_carry_the_grant_views_words():
    resources, _ = await _build()
    rows = {resource.key: resource for resource in resources}

    expected = {
        "agent:WeatherAgent": (_words("agent.see_class"), _words("agent.create")),
        "agent:WeatherAgent:inst1": (_words("agent.use"), _words("agent.manage")),
        "knowledge:corp": (None, _words("knowledge.manage_database")),
        "knowledge:corp:hr": (_words("knowledge.use"), _words("knowledge.manage")),
        "process:Onboarding:run1": (_words("process.use"), _words("process.manage")),
        "service:role": (_words("service.use"), _words("service.administer")),
        "service:agent": (_words("service.use"), None),
        "process:Onboarding": (None, None),
        "model:text-generation:Kimi-K2.6": (None, None),
    }
    for key, capabilities in expected.items():
        assert (rows[key].user_capability, rows[key].admin_capability) == capabilities, key


def test_level_words_are_listed_once_each_in_route_order():
    controller = _controller(
        "Knowledge",
        "KnowledgeController",
        [
            ("aihub.admin.knowledge.{database}", f"{_OPS}.knowledge.manage_database"),
            ("aihub.admin.knowledge.{database}.?>", f"{_OPS}.knowledge.manage_database"),
            ("aihub.admin.knowledge.{database}.?*", f"{_OPS}.knowledge.create"),
        ],
    )

    capabilities = AccessMatrixResourceCatalog._level_capabilities_for(controller, LocaleHandler("en"))

    assert capabilities[1] == (None, f"{_words('knowledge.manage_database')}, {_words('knowledge.create')}")
    assert capabilities[2] == (None, None)


@pytest.mark.asyncio
async def test_only_the_conversation_metadata_model_carries_a_description():
    resources, _ = await _build()
    rows = {resource.key: resource for resource in resources}

    assert rows["model:text-generation:Kimi-K2.6"].description == _words(
        "model.use", "conversation_metadata_description"
    )
    assert rows["model:text-generation:Apertus-70B"].description is None
    assert rows["model:embedding:bge-m3"].description is None


@pytest.mark.asyncio
async def test_a_closed_section_gate_does_not_empty_the_rows_beneath_it():
    rows = await _rows(["aihub.user.service.openai", "aihub.user.model.>"])

    assert _level(rows, "service:model") is AccessMatrixLevel.NONE
    assert rows["model:text-generation"].parent_key == "service:model"
    assert _level(rows, "model:text-generation:Kimi-K2.6") is AccessMatrixLevel.USER
    assert _level(rows, "model:embedding:bge-m3") is AccessMatrixLevel.USER


class _TwoClassAgentService(_AgentService):
    classes = [("WeatherAgent", "Weather Agent"), ("ReportAgent", "Report Agent")]


@pytest.mark.asyncio
async def test_new_services_and_classes_appear_without_configuration():
    controllers = [*_controllers(), _controller("Reports", "ReportController", [("aihub.user.?>", None)])]

    resources, _ = await _build(controllers=controllers, agent_service=_TwoClassAgentService)

    keys = {resource.key for resource in resources}
    assert {"service:report", "agent:ReportAgent"} <= keys
