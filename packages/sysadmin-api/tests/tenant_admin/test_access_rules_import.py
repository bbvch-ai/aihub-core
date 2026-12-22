"""Export and import of a tenant's access rules against the test database: the file round-trips between
tenants, the preview writes nothing, each record gets its own action, a bad line or a misfit action rejects the
whole import, and no action deletes a role."""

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
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_action import (
    AccessRulesImportAction,
)
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_access_rules_service import TenantAccessRulesService

SOURCE_RULES = ["aihub.user.agent.>", "aihub.admin.service.roles"]
ADD, REPLACE, SKIP, CREATE = (
    AccessRulesImportAction.ADD,
    AccessRulesImportAction.REPLACE,
    AccessRulesImportAction.SKIP,
    AccessRulesImportAction.CREATE,
)
MIXED_FILE = (
    "tenant_rules:\n  - aihub.user.agent.>\n"
    "roles:\n"
    "  - name: Finance\n    description: Controlling\n    rules:\n      - aihub.user.knowledge.controlling.>\n"
    "  - name: Support\n    description: Support desk\n    rules:\n      - aihub.user.agent.helpdesk.*\n"
    "  - name: Legal\n    description: Legal team\n    rules:\n      - aihub.user.knowledge.legal.>\n"
    "  - name: Readers\n    description: Readers\n    rules:\n      - aihub.user.knowledge.sample.>\n"
)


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


def _tenant_rules(tenant_id: str) -> list[str]:
    return list(TenantMetadataEntity.objects(id=tenant_id).first().access_rules)


def _request(
    content: str, tenant_rules_action=None, preview_fingerprint=None, **role_actions
) -> AccessRulesImportRequest:
    return AccessRulesImportRequest(
        content=content,
        tenant_rules_action=tenant_rules_action,
        role_actions=role_actions,
        preview_fingerprint=preview_fingerprint,
    )


@pytest.mark.asyncio
async def test_exported_file_reproduces_tenant_rules_and_roles_in_another_tenant(tenant_ids):
    source, target = tenant_ids
    content = TenantAccessRulesService.export_file(source).content

    await TenantAccessRulesService.import_file(target, _request(content))

    assert _tenant_rules(target) == SOURCE_RULES
    assert _rules_by_role(target) == _rules_by_role(source)


def test_export_is_plain_editable_yaml(tenant_ids):
    source, _ = tenant_ids
    exported = TenantAccessRulesService.export_file(source)

    assert exported.file_name == f"{source}-access-rules.yaml"
    assert "  - aihub.user.knowledge.finance.>\n" in exported.content
    assert "- name: Finance\n" in exported.content


@pytest.mark.asyncio
async def test_preview_lists_each_record_with_its_status_and_default_and_writes_nothing(tenant_ids):
    source, _ = tenant_ids
    same_support = MIXED_FILE.replace("aihub.user.agent.helpdesk.*", "aihub.user.agent.support.*")

    preview = await TenantAccessRulesService.preview_import(source, same_support)

    summary = [(record.name, record.status, record.default_action) for record in preview.records]
    assert summary == [
        (None, "exists", ADD),
        ("Legal", "new", CREATE),
        ("Readers", "new", CREATE),
        ("Finance", "exists", ADD),
        ("Support", "same", None),
    ]
    finance = next(record for record in preview.records if record.name == "Finance")
    assert finance.outcomes[ADD].rules_removed == []
    assert finance.outcomes[REPLACE].rules_removed == ["aihub.user.knowledge.finance.>"]
    assert finance.outcomes[REPLACE].description == "Controlling"
    assert _tenant_rules(source) == SOURCE_RULES
    assert set(_rules_by_role(source)) == {"Finance", "Support"}


@pytest.mark.asyncio
async def test_each_record_gets_the_action_picked_for_it(tenant_ids):
    source, _ = tenant_ids

    await TenantAccessRulesService.import_file(
        source, _request(MIXED_FILE, REPLACE, Finance=REPLACE, Support=SKIP, Legal=SKIP)
    )

    assert _tenant_rules(source) == ["aihub.user.agent.>"]
    assert _rules_by_role(source) == {
        "Finance": ["aihub.user.knowledge.controlling.>"],
        "Readers": ["aihub.user.knowledge.sample.>"],
        "Support": ["aihub.user.agent.support.*"],
    }
    assert RoleEntity.objects(tenant_id=source, name="Finance").first().description == "Controlling"


@pytest.mark.asyncio
async def test_records_without_a_pick_get_their_default_which_removes_nothing(tenant_ids):
    source, _ = tenant_ids

    await TenantAccessRulesService.import_file(source, _request(MIXED_FILE))

    assert _tenant_rules(source) == SOURCE_RULES
    assert _rules_by_role(source)["Finance"] == ["aihub.user.knowledge.finance.>", "aihub.user.knowledge.controlling.>"]
    assert RoleEntity.objects(tenant_id=source, name="Finance").first().description == "Finance team"
    assert {"Legal", "Readers"} <= set(_rules_by_role(source))


@pytest.mark.parametrize(
    "request_args, expected_detail",
    [
        ({"Legal": REPLACE}, "'replace' is not possible for role 'Legal' (new)."),
        ({"Finance": CREATE}, "'create' is not possible for role 'Finance' (exists)."),
        ({"Nobody": ADD}, "The file has no role named Nobody."),
    ],
)
@pytest.mark.asyncio
async def test_an_action_that_does_not_fit_rejects_the_import_and_writes_nothing(
    tenant_ids, request_args, expected_detail
):
    source, _ = tenant_ids

    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(source, _request(MIXED_FILE, **request_args))

    assert error.value.status_code == 422
    assert error.value.detail == expected_detail
    assert set(_rules_by_role(source)) == {"Finance", "Support"}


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
    assert _tenant_rules(target) == []
    assert _rules_by_role(target) == {}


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
    preview = await TenantAccessRulesService.preview_import(target, content)
    await TenantAccessRulesService.import_file(target, _request(content, REPLACE))

    tenant_user = next(record for record in preview.records if record.name == "AIHubTenantUser")
    assert tenant_user.status == "same"

    assert "general-assistant-aaaaaa" not in content
    assert _tenant_rules(target) == [*SOURCE_RULES, _assistant_rule("general-assistant-bbbbbb")]
    assert _rules_by_role(target)["AIHubTenantUser"] == [_assistant_rule("general-assistant-bbbbbb")]


@pytest.mark.asyncio
async def test_tenant_rules_are_a_record_only_when_the_file_has_the_section(tenant_ids):
    source, _ = tenant_ids

    roles_only = await TenantAccessRulesService.preview_import(source, "roles: []\n")
    await TenantAccessRulesService.import_file(source, _request("tenant_rules: []\n", REPLACE))

    assert roles_only.records == []
    assert _tenant_rules(source) == []


@pytest.mark.asyncio
async def test_role_created_meanwhile_stops_the_import_with_a_conflict(tenant_ids, monkeypatch):
    _, target = tenant_ids

    def raise_not_unique(**_kwargs):
        raise NotUniqueError("duplicate")

    monkeypatch.setattr(RoleEntity, "create_tenant_role", raise_not_unique)
    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(target, _request(MIXED_FILE))

    assert error.value.status_code == 409
    assert _tenant_rules(target) == []


@pytest.mark.asyncio
async def test_role_deleted_meanwhile_stops_the_import_and_names_what_was_applied(tenant_ids, monkeypatch):
    source, _ = tenant_ids
    monkeypatch.setattr(RoleEntity, "update_role", lambda **_kwargs: None)
    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(source, _request(MIXED_FILE))

    assert error.value.status_code == 409
    assert "was deleted while importing" in error.value.detail
    assert "Already imported: Legal, Readers." in error.value.detail


@pytest.mark.asyncio
async def test_import_is_rejected_when_the_tenant_changed_after_the_preview(tenant_ids):
    _, target = tenant_ids
    preview = await TenantAccessRulesService.preview_import(target, MIXED_FILE)
    RoleEntity.create_tenant_role("Legal", "Added meanwhile", ["aihub.user.agent.>"], target)

    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(
            target, _request(MIXED_FILE, preview_fingerprint=preview.fingerprint)
        )

    assert error.value.status_code == 409
    assert "changed after the preview" in error.value.detail
    assert set(_rules_by_role(target)) == {"Legal"}


@pytest.mark.asyncio
async def test_import_with_the_current_fingerprint_writes(tenant_ids):
    _, target = tenant_ids
    preview = await TenantAccessRulesService.preview_import(target, MIXED_FILE)

    await TenantAccessRulesService.import_file(target, _request(MIXED_FILE, preview_fingerprint=preview.fingerprint))

    assert set(_rules_by_role(target)) == {"Finance", "Support", "Legal", "Readers"}


@pytest.mark.asyncio
async def test_a_stored_description_with_surrounding_whitespace_still_matches_the_file(tenant_ids):
    _, target = tenant_ids
    RoleEntity.create_tenant_role("Padded", " Padded ", ["aihub.user.agent.>"], target)
    content = "roles:\n  - name: Padded\n    description: Padded\n    rules:\n      - aihub.user.agent.>\n"

    preview = await TenantAccessRulesService.preview_import(target, content)

    assert preview.records[0].status == "same"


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
        ("roles:\n  - name: ~\n    description: x\n", "Line 2: A role name must be plain text."),
        ("roles:\n  - name: A\n    description: null\n", "Line 3: A role description must be plain text."),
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
