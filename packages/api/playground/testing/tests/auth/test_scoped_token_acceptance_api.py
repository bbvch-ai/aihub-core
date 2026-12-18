"""What a scoped API token reaches, through the real token handler.

Each token is a real ``BearerToken`` row authenticated by ``TokenAuthHandler``, so the stored scope, the identity it
yields and the controller gates are exercised together. The suite's fakes make every owner a tenant admin of a tenant
that allows everything, so any refusal here comes from the scope; the services behind the routes are stubbed.
"""

import secrets
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from mongoengine import connect, disconnect
from swiss_ai_hub.core.auth.dependencies.token_auth_handler.token_auth_handler import TokenAuthHandler
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings
from swiss_ai_hub.core.persistence.access.entities.bearer_token import TOKEN_PREFIX, BearerToken
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

from swiss_ai_hub.api.routes.agent.agent_controller import AgentController
from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.knowledge.knowledge_controller import KnowledgeController
from swiss_ai_hub.api.routes.knowledge.knowledge_service import KnowledgeService
from swiss_ai_hub.api.routes.token.token_controller import TokenController
from swiss_ai_hub.api.routes.token.token_service import TokenService
from swiss_ai_hub.api.runners.api_test_runner import ApiTestRunner

BASE = "/api/v1/active"
OWNER_OID = str(ObjectId())

HR_BOT = "/agents/classes/RAGAgent/instances/hr-bot/threads"
FINANCE_BOT = "/agents/classes/RAGAgent/instances/finance-bot/threads"
MANUALS = "/knowledge/databases/manuals/namespaces/devices/documents"
CONTRACTS = "/knowledge/databases/contracts/namespaces/devices/documents"
INGESTORS = "/knowledge/ingestors"
TOKENS = "/tokens/"

HR_BOT_SCOPE = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]
MANUALS_SCOPE = ["aihub.user.service.knowledge", "aihub.user.knowledge.manuals.>"]
USER_RULES_SCOPE = ["aihub.user.>"]
FULL_ACCESS_SCOPE = ["aihub.admin.>"]


@pytest.fixture(autouse=True)
def _stubbed_services(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
        uuidRepresentation="standard",
    )
    monkeypatch.setattr(AgentService, "get_agent_instance_threads", AsyncMock(return_value=(0, [])))
    monkeypatch.setattr(KnowledgeService, "get_paginated_documents", MagicMock(return_value=(0, [])))
    monkeypatch.setattr(KnowledgeService, "get_ingestors", MagicMock(return_value=[]))
    yield
    BearerToken.objects(user_oid=OWNER_OID).delete()
    disconnect()


@pytest.fixture
def client() -> TestClient:
    auth = TokenAuthHandler()
    runner = ApiTestRunner()
    runner.mount(
        AgentController(auth=auth).get_agent_instance_threads(),
        KnowledgeController(auth=auth).get_documents_for_namespace().get_ingestors(),
        TokenController(auth=auth).create_token().list_tokens().revoke_token(),
    )
    return TestClient(runner.create_app())


def _token(scope: list[str] | None = None) -> str:
    return BearerToken.create_new_token("script", datetime.now(UTC) + timedelta(hours=1), OWNER_OID, scope).token


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _statuses(client: TestClient, token: str, *paths: str) -> list[int]:
    return [client.get(f"{BASE}{path}", headers=_headers(token)).status_code for path in paths]


def _create_request(scope: list[str] | None = None) -> dict:
    request = {"name": "minted", "expiry_date": (datetime.now(UTC) + timedelta(days=1)).isoformat()}
    return request if scope is None else {**request, "scope": scope}


def test_an_agent_scoped_token_calls_its_agent_and_is_refused_every_other_agent_and_knowledge(
    client: TestClient,
) -> None:
    assert _statuses(client, _token(HR_BOT_SCOPE), HR_BOT, FINANCE_BOT, MANUALS) == [200, 403, 403]


def test_a_knowledge_scoped_token_browses_its_database_and_is_refused_every_other(client: TestClient) -> None:
    assert _statuses(client, _token(MANUALS_SCOPE), MANUALS, CONTRACTS, HR_BOT) == [200, 403, 403]


def test_a_user_rules_scope_is_refused_admin_functions_although_its_owner_is_a_tenant_admin(
    client: TestClient,
) -> None:
    assert _statuses(client, _token(USER_RULES_SCOPE), MANUALS, HR_BOT, INGESTORS) == [200, 200, 403]


def test_a_full_access_token_reaches_what_its_owner_reaches(client: TestClient) -> None:
    paths = (HR_BOT, FINANCE_BOT, MANUALS, CONTRACTS, INGESTORS)

    assert _statuses(client, _token(), *paths) == [200] * len(paths)


def test_a_token_is_refused_on_the_call_after_its_owner_loses_the_agent(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _token(HR_BOT_SCOPE)
    before = _statuses(client, token, HR_BOT)

    finance_only = {"aihub.user.service.agent", "aihub.user.agent.RAGAgent.finance-bot"}
    monkeypatch.setattr(RoleEntity, "get_access_rules_for_roles", MagicMock(return_value=finance_only))

    assert (before, _statuses(client, token, HR_BOT)) == ([200], [403])


def test_a_sys_admins_token_is_held_to_its_scope(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the sysadmin bypass the scope applies to a sysadmin's token as to anyone's."""
    monkeypatch.setattr(KeycloakAdminService, "get_user_realm_roles", AsyncMock(return_value=[SYS_ADMIN_ROLE]))

    assert _statuses(client, _token(HR_BOT_SCOPE), HR_BOT, FINANCE_BOT) == [200, 403]


def test_a_token_from_before_scopes_keeps_working_and_is_listed_with_full_access(client: TestClient) -> None:
    legacy = f"{TOKEN_PREFIX}{secrets.token_urlsafe(48)}"
    BearerToken._get_collection().insert_one(
        {
            "_version": 1,
            "user_oid": OWNER_OID,
            "name": "legacy",
            "token": legacy,
            "expiry_date": datetime.now(UTC) + timedelta(hours=1),
            "is_static": False,
        }
    )

    reached = _statuses(client, legacy, FINANCE_BOT, INGESTORS)
    listed = client.get(f"{BASE}{TOKENS}", headers=_headers(legacy)).json()

    assert reached == [200, 200]
    assert [token["scope"] for token in listed] == [FULL_ACCESS_SCOPE]


def test_the_static_superuser_token_ignores_a_scope_on_its_row(client: TestClient) -> None:
    static = BearerToken.upsert_static_token(
        name="superuser-static-token",
        token_value=f"{TOKEN_PREFIX}{secrets.token_urlsafe(48)}",
        expiry_date=datetime.now(UTC) + timedelta(hours=1),
        user_oid=OWNER_OID,
    )
    BearerToken.objects(id=static.id).update(set__scope=HR_BOT_SCOPE)

    assert _statuses(client, static.token, FINANCE_BOT, MANUALS, INGESTORS) == [200, 200, 200]


def test_a_scoped_token_cannot_create_tokens_but_lists_and_revokes_them(client: TestClient) -> None:
    headers = _headers(_token([*HR_BOT_SCOPE, "aihub.user.service.token"]))
    other = BearerToken.create_new_token("other", datetime.now(UTC) + timedelta(hours=1), OWNER_OID)

    created = client.post(f"{BASE}{TOKENS}", json=_create_request(), headers=headers)
    listed = client.get(f"{BASE}{TOKENS}", headers=headers)
    revoked = client.delete(f"{BASE}/tokens/{other.id}", headers=headers)

    assert (created.status_code, listed.status_code, revoked.status_code) == (403, 200, 200)
    assert created.json()["detail"] == TokenService.MINTING_REFUSED_DETAIL


def test_a_full_access_token_creates_a_token_held_to_the_scope_it_names(client: TestClient) -> None:
    created = client.post(f"{BASE}{TOKENS}", json=_create_request(HR_BOT_SCOPE), headers=_headers(_token()))

    assert created.status_code == 201, created.text
    assert created.json()["scope"] == HR_BOT_SCOPE
    assert _statuses(client, created.json()["token"], HR_BOT, FINANCE_BOT) == [200, 403]
