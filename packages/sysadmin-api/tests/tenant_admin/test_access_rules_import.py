"""Export and import of a tenant's access rules against the test database: the file round-trips between
tenants, the preview writes nothing, a bad line rejects the whole file, and no mode deletes a role."""

from collections.abc import Generator
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from mongoengine import NotUniqueError, connect, disconnect
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.keycloak.models.keycloak_group import KeycloakGroup
from swiss_ai_hub.core.infrastructure import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_parser import AccessRulesFileParser
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_mode import AccessRulesImportMode
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_access_rules_service import TenantAccessRulesService

SOURCE_RULES = ["aihub.user.agent.>", "aihub.admin.service.roles"]


@pytest.fixture
def tenant_ids(monkeypatch: pytest.MonkeyPatch) -> Generator[tuple[str, str]]:
    """Two real tenant rows; the conftest's mocked metadata lookup is swapped back for the real one."""
    source, target = f"src-{uuid4().hex[:8]}", f"dst-{uuid4().hex[:8]}"
    connect(db=AIHubSettings().MONGO_MAIN_DB_NAME, host=MongoSettings().CONNECTION_STRING.get_secret_value())
    monkeypatch.setattr(
        TenantMetadataEntity,
        "get_metadata_by_tenant_id",
        lambda tenant_id: TenantMetadataEntity.objects(id=tenant_id).first(),
    )
    monkeypatch.setattr(
        KeycloakAdminService, "get_tenant_group", AsyncMock(return_value=KeycloakGroup(id="kc", name="t"))
    )
    TenantMetadataEntity.create_tenant_metadata(tenant_id=source, name="Source", access_rules=SOURCE_RULES)
    TenantMetadataEntity.create_tenant_metadata(tenant_id=target, name="Target")
    RoleEntity.create_tenant_role("Finance", "Finance team", ["aihub.user.knowledge.finance.>"], source)
    RoleEntity.create_tenant_role("Support", "Support desk", ["aihub.user.agent.support.*"], source)
    yield source, target
    for tenant_id in (source, target):
        RoleEntity.objects(tenant_id=tenant_id).delete()
        TenantMetadataEntity.objects(id=tenant_id).delete()
    disconnect()


def _rules_by_role(tenant_id: str) -> dict[str, list[str]]:
    return {role.name: list(role.access_rules) for role in RoleEntity.get_roles_for_tenant(tenant_id)}


def _request(content: str, mode: AccessRulesImportMode = AccessRulesImportMode.ADD) -> AccessRulesImportRequest:
    return AccessRulesImportRequest(content=content, mode=mode)


@pytest.mark.asyncio
async def test_exported_file_reproduces_tenant_rules_and_roles_in_another_tenant(tenant_ids):
    source, target = tenant_ids
    content = TenantAccessRulesService.export_file(source).content

    await TenantAccessRulesService.import_file(target, _request(content))

    assert TenantMetadataEntity.objects(id=target).first().access_rules == SOURCE_RULES
    assert _rules_by_role(target) == _rules_by_role(source)


def test_export_is_plain_editable_yaml(tenant_ids):
    source, _ = tenant_ids
    exported = TenantAccessRulesService.export_file(source)
    file_name, content = exported.file_name, exported.content

    assert file_name == f"{source}-access-rules.yaml"
    assert "  - aihub.user.knowledge.finance.>\n" in content
    assert "- name: Finance\n" in content


@pytest.mark.asyncio
async def test_preview_lists_changes_and_writes_nothing(tenant_ids):
    source, target = tenant_ids
    content = TenantAccessRulesService.export_file(source).content

    preview = await TenantAccessRulesService.preview_import(target, _request(content))

    assert preview.tenant_rules_added == SOURCE_RULES
    assert {change.name for change in preview.role_changes if change.is_new} == {"Finance", "Support"}
    assert TenantMetadataEntity.objects(id=target).first().access_rules == []
    assert _rules_by_role(target) == {}


@pytest.mark.asyncio
async def test_invalid_rule_rejects_whole_file_and_names_its_line(tenant_ids):
    _, target = tenant_ids
    content = (
        "tenant_rules:\n"
        "  - aihub.user.agent.>\n"
        "roles:\n"
        "  - name: Finance\n"
        "    description: Finance team\n"
        "    rules:\n"
        "      - not a rule\n"
    )

    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(target, _request(content))

    assert error.value.status_code == 422
    assert error.value.detail.startswith("Line 7:")
    assert TenantMetadataEntity.objects(id=target).first().access_rules == []
    assert _rules_by_role(target) == {}


@pytest.mark.asyncio
async def test_add_keeps_existing_rules_and_replace_overwrites_them_but_neither_deletes_roles(tenant_ids):
    source, _ = tenant_ids
    RoleEntity.create_tenant_role("Legal", "Legal team", ["aihub.user.agent.legal.*"], source)
    content = "roles:\n  - name: Finance\n    description: Finance team\n    rules:\n      - aihub.user.agent.>\n"

    added = await TenantAccessRulesService.preview_import(source, _request(content, AccessRulesImportMode.ADD))
    replaced = await TenantAccessRulesService.import_file(source, _request(content, AccessRulesImportMode.REPLACE))

    assert added.overlaps_existing
    assert added.role_changes[0].rules_removed == []
    assert replaced.role_changes[0].rules_removed == ["aihub.user.knowledge.finance.>"]
    assert set(replaced.untouched_roles) == {"Legal", "Support"}
    assert _rules_by_role(source) == {
        "Finance": ["aihub.user.agent.>"],
        "Legal": ["aihub.user.agent.legal.*"],
        "Support": ["aihub.user.agent.support.*"],
    }
    assert TenantMetadataEntity.objects(id=source).first().access_rules == SOURCE_RULES


@pytest.mark.parametrize(
    "content, expected_detail",
    [
        ("roles:\n  - name: A\n    description: a: b\n", "Line 3: not valid YAML"),
        ("tenant_rules: []\nmembers: []\n", "Line 2: unknown key 'members'"),
        (
            "roles:\n  - name: A\n    description: x\n  - name: A\n    description: y\n",
            "Line 4: role 'A' appears more than once.",
        ),
        ("roles:\n  - name: AIHubSysAdmin\n    description: x\n", "Line 2: the role name 'AIHubSysAdmin' is reserved"),
        ("roles:\n  - name: A\n", "Line 2: role 'A' needs a 'description'."),
        ("? [a]\n: 1\n", "Line 1: A key must be plain text."),
        ("tenant_rules: []\nroles: []\ntenant_rules: []\n", "Line 3: key 'tenant_rules' appears more than once."),
    ],
)
def test_parser_names_the_offending_line(content, expected_detail):
    with pytest.raises(HTTPException) as error:
        AccessRulesFileParser.parse(content)

    assert error.value.detail.startswith(expected_detail)


def test_empty_file_imports_nothing():
    parsed = AccessRulesFileParser.parse("# nothing yet\n")

    assert parsed.tenant_rules is None
    assert parsed.roles == []


def test_empty_rules_key_means_an_empty_list():
    parsed = AccessRulesFileParser.parse("tenant_rules:\nroles:\n  - name: A\n    description: x\n    rules:\n")

    assert parsed.tenant_rules == []
    assert parsed.roles[0].rules == []


def _assistant_rule(agent_id: str) -> str:
    return AccessChecker.agent_instance_user_rule("UniversalAgent", agent_id)


def _with_default_assistant(tenant_id: str, agent_id: str, tenant_rules: list[str]) -> None:
    TenantMetadataEntity.objects(id=tenant_id).delete()
    TenantMetadataEntity.create_tenant_metadata(
        tenant_id=tenant_id, name=tenant_id, access_rules=[*tenant_rules, _assistant_rule(agent_id)]
    )
    TenantMetadataEntity.objects(id=tenant_id).update(set__default_agent_id=agent_id)
    RoleEntity.create_tenant_role("AIHubTenantUser", "Tenant user", [_assistant_rule(agent_id)], tenant_id)


@pytest.mark.asyncio
async def test_default_assistant_rules_stay_with_their_own_tenant(tenant_ids):
    source, target = tenant_ids
    _with_default_assistant(source, "general-assistant-aaaaaa", SOURCE_RULES)
    _with_default_assistant(target, "general-assistant-bbbbbb", [])

    content = TenantAccessRulesService.export_file(source).content
    await TenantAccessRulesService.import_file(target, _request(content, AccessRulesImportMode.REPLACE))

    assert "general-assistant-aaaaaa" not in content
    assert TenantMetadataEntity.objects(id=target).first().access_rules == [
        *SOURCE_RULES,
        _assistant_rule("general-assistant-bbbbbb"),
    ]
    assert _rules_by_role(target)["AIHubTenantUser"] == [_assistant_rule("general-assistant-bbbbbb")]


@pytest.mark.asyncio
async def test_replace_clears_tenant_rules_only_when_the_file_has_the_section(tenant_ids):
    source, _ = tenant_ids
    roles_only = "roles: []\n"
    emptied = "tenant_rules: []\n"

    kept = await TenantAccessRulesService.preview_import(source, _request(roles_only, AccessRulesImportMode.REPLACE))
    cleared = await TenantAccessRulesService.import_file(source, _request(emptied, AccessRulesImportMode.REPLACE))

    assert kept.tenant_rules_removed == []
    assert cleared.tenant_rules_removed == SOURCE_RULES
    assert TenantMetadataEntity.objects(id=source).first().access_rules == []


@pytest.mark.asyncio
async def test_replace_takes_the_file_description_and_add_keeps_the_role_own(tenant_ids):
    source, _ = tenant_ids
    content = (
        "roles:\n  - name: Finance\n    description: Controlling\n    rules:\n      - aihub.user.knowledge.finance.>\n"
    )

    added = await TenantAccessRulesService.preview_import(source, _request(content, AccessRulesImportMode.ADD))
    replaced = await TenantAccessRulesService.import_file(source, _request(content, AccessRulesImportMode.REPLACE))

    assert added.role_changes == []
    assert replaced.role_changes[0].description == "Controlling"
    assert RoleEntity.objects(tenant_id=source, name="Finance").first().description == "Controlling"


@pytest.mark.asyncio
async def test_mode_choice_is_not_needed_when_nothing_overlaps(tenant_ids):
    _, target = tenant_ids
    content = "roles:\n  - name: Fresh\n    description: New role\n"

    preview = await TenantAccessRulesService.preview_import(target, _request(content))

    assert preview.overlaps_existing is False


@pytest.mark.asyncio
async def test_role_created_meanwhile_stops_the_import_with_a_conflict(tenant_ids, monkeypatch):
    _, target = tenant_ids

    def raise_not_unique(**_kwargs):
        raise NotUniqueError("duplicate")

    monkeypatch.setattr(RoleEntity, "create_tenant_role", raise_not_unique)
    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(
            target,
            _request("tenant_rules:\n  - aihub.user.agent.>\nroles:\n  - name: Fresh\n    description: New role\n"),
        )

    assert error.value.status_code == 409
    assert TenantMetadataEntity.objects(id=target).first().access_rules == []
