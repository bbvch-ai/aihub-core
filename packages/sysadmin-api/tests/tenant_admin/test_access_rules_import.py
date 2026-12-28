"""Export and import of a tenant's access rules against the test database: the file round-trips between
tenants, the preview writes nothing, only picked rules are written, a bad line or a misfit pick rejects the whole
import, and no import deletes a role."""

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
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_preview import AccessRulesImportPreview
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record_changes import AccessRulesRecordChanges
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_access_rules_service import TenantAccessRulesService

SOURCE_RULES = ["aihub.user.agent.>", "aihub.admin.service.roles"]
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


def _picks(add: list[str] | None = None, remove: list[str] | None = None) -> AccessRulesRecordChanges:
    return AccessRulesRecordChanges(add=add or [], remove=remove or [])


def _request(content: str, tenant_rules=None, preview_fingerprint=None, **roles) -> AccessRulesImportRequest:
    return AccessRulesImportRequest(
        content=content, tenant_rules=tenant_rules, roles=roles, preview_fingerprint=preview_fingerprint
    )


def _request_for_everything(content: str, preview: AccessRulesImportPreview) -> AccessRulesImportRequest:
    """Picks every rule the preview offers, additions and removals alike."""
    picks = {record.name: _picks(record.rules_to_add, record.rules_to_remove) for record in preview.records}
    return _request(content, picks.pop(None), preview.fingerprint, **picks)


async def _import_everything(tenant_id: str, content: str) -> None:
    preview = await TenantAccessRulesService.preview_import(tenant_id, content)
    await TenantAccessRulesService.import_file(tenant_id, _request_for_everything(content, preview))


@pytest.mark.asyncio
async def test_exported_file_reproduces_tenant_rules_and_roles_in_another_tenant(tenant_ids):
    source, target = tenant_ids
    content = TenantAccessRulesService.export_file(source).content

    await _import_everything(target, content)

    assert _tenant_rules(target) == SOURCE_RULES
    assert _rules_by_role(target) == _rules_by_role(source)


def test_export_is_plain_editable_yaml(tenant_ids):
    source, _ = tenant_ids
    exported = TenantAccessRulesService.export_file(source)

    assert exported.file_name == f"{source}-access-rules.yaml"
    assert "  - aihub.user.knowledge.finance.>\n" in exported.content
    assert "- name: Finance\n" in exported.content
    assert "tenant_name: Source\n" in exported.content


@pytest.mark.asyncio
async def test_preview_compares_every_record_rule_by_rule_and_writes_nothing(tenant_ids):
    source, _ = tenant_ids
    RoleEntity.create_tenant_role("Auditors", "Auditors", ["aihub.user.knowledge.audit.>"], source)
    same_support = "tenant_name: Pilot\n" + MIXED_FILE.replace("helpdesk", "support")

    preview = await TenantAccessRulesService.preview_import(source, same_support)

    assert preview.source_tenant_name == "Pilot"
    assert [record.model_dump(exclude_defaults=True) for record in preview.records] == [
        {
            "name": None,
            "status": "differs",
            "rules_to_remove": ["aihub.admin.service.roles"],
            "unchanged_rules": ["aihub.user.agent.>"],
        },
        {
            "name": "Legal",
            "status": "new",
            "description": "Legal team",
            "rules_to_add": ["aihub.user.knowledge.legal.>"],
        },
        {
            "name": "Readers",
            "status": "new",
            "description": "Readers",
            "rules_to_add": ["aihub.user.knowledge.sample.>"],
        },
        {
            "name": "Finance",
            "status": "differs",
            "rules_to_add": ["aihub.user.knowledge.controlling.>"],
            "rules_to_remove": ["aihub.user.knowledge.finance.>"],
        },
        {"name": "Support", "status": "same", "unchanged_rules": ["aihub.user.agent.support.*"]},
        {"name": "Auditors", "status": "not_in_file", "unchanged_rules": ["aihub.user.knowledge.audit.>"]},
    ]
    assert _tenant_rules(source) == SOURCE_RULES
    assert set(_rules_by_role(source)) == {"Auditors", "Finance", "Support"}


@pytest.mark.asyncio
async def test_only_the_picked_rules_are_written(tenant_ids):
    source, _ = tenant_ids
    content = MIXED_FILE.replace(
        "      - aihub.user.knowledge.controlling.>\n",
        "      - aihub.user.knowledge.controlling.>\n      - aihub.user.knowledge.budget.>\n",
    )

    await TenantAccessRulesService.import_file(
        source,
        _request(
            content,
            _picks(remove=["aihub.admin.service.roles"]),
            Finance=_picks(["aihub.user.knowledge.budget.>"], ["aihub.user.knowledge.finance.>"]),
            Readers=_picks(),
        ),
    )

    assert _tenant_rules(source) == ["aihub.user.agent.>"]
    assert _rules_by_role(source) == {
        "Finance": ["aihub.user.knowledge.budget.>"],
        "Readers": [],
        "Support": ["aihub.user.agent.support.*"],
    }
    assert RoleEntity.objects(tenant_id=source, name="Finance").first().description == "Finance team"
    assert RoleEntity.objects(tenant_id=source, name="Readers").first().description == "Readers"


@pytest.mark.asyncio
async def test_an_import_without_picks_writes_nothing(tenant_ids):
    source, _ = tenant_ids
    before = _rules_by_role(source)

    await TenantAccessRulesService.import_file(source, _request(MIXED_FILE))

    assert _tenant_rules(source) == SOURCE_RULES
    assert _rules_by_role(source) == before


@pytest.mark.parametrize(
    "tenant_rules, roles, expected_detail",
    [
        (None, {"Nobody": _picks()}, "Neither the file nor the tenant has a role named Nobody."),
        (
            None,
            {"Legal": _picks(["aihub.admin.>"])},
            "This import cannot change 'aihub.admin.>' in role 'Legal'.",
        ),
        (
            None,
            {"Auditors": _picks(remove=["aihub.user.knowledge.audit.>"])},
            "This import cannot change 'aihub.user.knowledge.audit.>' in role 'Auditors'.",
        ),
        (
            _picks(remove=["aihub.user.agent.>"]),
            {"Legal": _picks()},
            "This import cannot change 'aihub.user.agent.>' in the tenant-level rules.",
        ),
    ],
)
@pytest.mark.asyncio
async def test_a_pick_the_preview_does_not_offer_rejects_the_import_and_writes_nothing(
    tenant_ids, tenant_rules, roles, expected_detail
):
    source, _ = tenant_ids
    RoleEntity.create_tenant_role("Auditors", "Auditors", ["aihub.user.knowledge.audit.>"], source)
    before = _rules_by_role(source)

    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(source, _request(MIXED_FILE, tenant_rules, **roles))

    assert error.value.status_code == 422
    assert error.value.detail == expected_detail
    assert _rules_by_role(source) == before
    assert _tenant_rules(source) == SOURCE_RULES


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
    await _import_everything(target, content)

    tenant_user = next(record for record in preview.records if record.name == "AIHubTenantUser")
    assert tenant_user.status == "same"
    assert tenant_user.own_assistant_rules == [_assistant_rule("general-assistant-bbbbbb")]

    assert "general-assistant-aaaaaa" not in content
    assert _tenant_rules(target) == [_assistant_rule("general-assistant-bbbbbb"), *SOURCE_RULES]
    assert _rules_by_role(target)["AIHubTenantUser"] == [_assistant_rule("general-assistant-bbbbbb")]


@pytest.mark.asyncio
async def test_tenant_rules_can_change_only_when_the_file_has_the_section(tenant_ids):
    source, _ = tenant_ids

    roles_only = await TenantAccessRulesService.preview_import(source, "roles: []\n")
    await _import_everything(source, "tenant_rules: []\n")

    assert roles_only.records[0].status == "not_in_file"
    assert roles_only.records[0].unchanged_rules == SOURCE_RULES
    assert _tenant_rules(source) == []


@pytest.mark.asyncio
async def test_role_created_meanwhile_stops_the_import_with_a_conflict(tenant_ids, monkeypatch):
    _, target = tenant_ids

    def raise_not_unique(**_kwargs):
        raise NotUniqueError("duplicate")

    monkeypatch.setattr(RoleEntity, "create_tenant_role", raise_not_unique)
    with pytest.raises(HTTPException) as error:
        await _import_everything(target, MIXED_FILE)

    assert error.value.status_code == 409
    assert _tenant_rules(target) == []


@pytest.mark.asyncio
async def test_role_deleted_meanwhile_stops_the_import_and_names_what_was_applied(tenant_ids, monkeypatch):
    source, _ = tenant_ids
    monkeypatch.setattr(RoleEntity, "update_role", lambda **_kwargs: None)
    with pytest.raises(HTTPException) as error:
        await _import_everything(source, MIXED_FILE)

    assert error.value.status_code == 409
    assert "was deleted while importing" in error.value.detail
    assert "Already imported: Legal, Readers." in error.value.detail


@pytest.mark.asyncio
async def test_import_is_rejected_when_the_tenant_changed_after_the_preview(tenant_ids):
    _, target = tenant_ids
    preview = await TenantAccessRulesService.preview_import(target, MIXED_FILE)
    RoleEntity.create_tenant_role("Legal", "Added meanwhile", ["aihub.user.agent.>"], target)

    with pytest.raises(HTTPException) as error:
        await TenantAccessRulesService.import_file(target, _request_for_everything(MIXED_FILE, preview))

    assert error.value.status_code == 409
    assert "changed after the preview" in error.value.detail
    assert set(_rules_by_role(target)) == {"Legal"}


@pytest.mark.asyncio
async def test_import_with_the_current_fingerprint_writes(tenant_ids):
    _, target = tenant_ids
    preview = await TenantAccessRulesService.preview_import(target, MIXED_FILE)

    await TenantAccessRulesService.import_file(target, _request_for_everything(MIXED_FILE, preview))

    assert set(_rules_by_role(target)) == {"Finance", "Support", "Legal", "Readers"}


@pytest.mark.asyncio
async def test_a_different_description_alone_is_no_difference(tenant_ids):
    _, target = tenant_ids
    RoleEntity.create_tenant_role("Readers", "Stored text", ["aihub.user.agent.>"], target)
    content = "roles:\n  - name: Readers\n    description: File text\n    rules:\n      - aihub.user.agent.>\n"

    preview = await TenantAccessRulesService.preview_import(target, content)

    assert preview.records[1].status == "same"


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
        ("tenant_name: ~\n", "Line 1: The tenant name must be plain text."),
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
