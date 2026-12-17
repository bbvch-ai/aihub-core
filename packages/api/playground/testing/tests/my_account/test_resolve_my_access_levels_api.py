"""Covers the self-service access check that access-aware UI builds on (#1777).

The answer must be what the route guards enforce, never a second opinion, so the tenant ceiling and the existence
wildcards are asserted through HTTP and every answer is compared to ``AccessChecker.from_user``, the call each guard
makes. The role lookup is stubbed, so the rules each test names are the only ones in play.
"""

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from httpx import Response
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

from swiss_ai_hub.api.routes.access.dto.access_matrix_level import AccessMatrixLevel
from swiss_ai_hub.api.routes.my_account.dto.my_access_levels_request import MAX_PERMISSION_TEMPLATES
from swiss_ai_hub.api.routes.my_account.my_account_controller import MyAccountController
from swiss_ai_hub.api.runners.api_test_runner import ApiTestRunner

ROUTE = "/api/v1/customer-tenant/my-account/access-levels"

_MY_ACCOUNT_SERVICE = "aihub.user.service.myaccount"
_UNBOUNDED_CEILING = ["aihub.admin.>"]


def _identity(
    *,
    tenant_access_rules: list[str],
    is_sys_admin: bool = False,
    openwebui_sys_admin: bool = False,
    token_scope: list[str] | None = None,
) -> UserIdentity:
    return UserIdentity(
        id="68b1df1f4fa54f9aeab2e6b7",
        name="Tenant Member",
        email="member@customer.example",
        roles=["MemberRole"],
        acting_within_tenant=TenantIdentity(
            id="customer-tenant", name="Customer Tenant", access_rules=list(tenant_access_rules)
        ),
        is_sys_admin=is_sys_admin,
        openwebui_sys_admin=openwebui_sys_admin,
        token_scope=token_scope,
    )


class _AuthHandler(AuthHandler):
    """Signs every request in as one fixed identity."""

    def __init__(self, identity: UserIdentity) -> None:
        self._identity = identity

    async def __call__(self, request: Request) -> UserIdentity:
        return await self.authenticate_token("", request)

    async def authenticate_token(self, token_str: str, request: Request | None = None) -> UserIdentity:
        return self._identity


def _client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    role_rules: list[str],
    tenant_access_rules: list[str] = _UNBOUNDED_CEILING,
    is_sys_admin: bool = False,
    openwebui_sys_admin: bool = False,
    token_scope: list[str] | None = None,
) -> TestClient:
    monkeypatch.setattr(RoleEntity, "get_access_rules_for_roles", lambda roles, tenant_id: set(role_rules))
    identity = _identity(
        tenant_access_rules=tenant_access_rules,
        is_sys_admin=is_sys_admin,
        openwebui_sys_admin=openwebui_sys_admin,
        token_scope=token_scope,
    )
    runner = ApiTestRunner()
    runner.mount(MyAccountController(auth=_AuthHandler(identity)).resolve_my_access_levels())
    return TestClient(runner.create_app())


def _levels(client: TestClient, permission_templates: list[str]) -> dict[str, str]:
    response = client.post(ROUTE, json={"permission_templates": permission_templates})

    assert response.status_code == 200, response.text
    return response.json()["levels"]


def _validation_messages(response: Response) -> str:
    """Only the messages, because each 422 entry also echoes the whole request as its input."""
    assert response.status_code == 422
    return " ".join(error["msg"] for error in response.json()["detail"])


def test_concrete_templates_resolve_to_the_callers_level(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(
        monkeypatch,
        role_rules=["aihub.user.agent.RAGAgent.hr-bot", "aihub.admin.knowledge.handbook"],
    )

    assert _levels(
        client,
        [
            "aihub.user.agent.RAGAgent.hr-bot",
            "aihub.user.knowledge.handbook",
            "aihub.user.agent.RAGAgent.finance-bot",
        ],
    ) == {
        "aihub.user.agent.RAGAgent.hr-bot": "user",
        "aihub.user.knowledge.handbook": "admin",
        "aihub.user.agent.RAGAgent.finance-bot": "none",
    }


def test_an_admin_template_never_resolves_to_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Asking for admin is a yes/no question: user access to the same resource answers no."""
    client = _client(monkeypatch, role_rules=["aihub.user.agent.RAGAgent.hr-bot"])

    assert _levels(client, ["aihub.admin.agent.RAGAgent.hr-bot"]) == {"aihub.admin.agent.RAGAgent.hr-bot": "none"}


@pytest.mark.parametrize(
    ("role_rule", "permission_template", "expected"),
    [
        ("aihub.user.knowledge.handbook.reports", "aihub.user.knowledge.handbook.?>", "user"),
        ("aihub.user.knowledge.handbook.reports", "aihub.user.knowledge.handbook.?*", "user"),
        # A literal '*' asks for every namespace, which one namespace is not.
        ("aihub.user.knowledge.handbook.reports", "aihub.user.knowledge.handbook.*", "none"),
        # '?>' accepts a rule naming the node itself, '?*' only a rule below it.
        ("aihub.user.knowledge.handbook", "aihub.user.knowledge.handbook.?>", "user"),
        ("aihub.user.knowledge.handbook", "aihub.user.knowledge.handbook.?*", "none"),
        ("aihub.admin.agent.RAGAgent.>", "aihub.user.agent.RAGAgent.?*", "admin"),
        ("aihub.admin.agent.RAGAgent.>", "aihub.user.agent.?>", "admin"),
    ],
)
def test_existence_wildcards_resolve_as_the_route_guards_do(
    monkeypatch: pytest.MonkeyPatch, role_rule: str, permission_template: str, expected: str
) -> None:
    client = _client(monkeypatch, role_rules=[role_rule])

    assert _levels(client, [permission_template]) == {permission_template: expected}


def test_a_role_admin_is_capped_by_the_tenant_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(
        monkeypatch,
        role_rules=["aihub.admin.>"],
        tenant_access_rules=["aihub.user.agent.>", "aihub.admin.knowledge.handbook"],
    )

    assert _levels(
        client,
        [
            "aihub.user.agent.RAGAgent.hr-bot",
            "aihub.user.knowledge.handbook",
            "aihub.user.knowledge.finance",
            "aihub.user.process.?>",
        ],
    ) == {
        "aihub.user.agent.RAGAgent.hr-bot": "user",
        "aihub.user.knowledge.handbook": "admin",
        "aihub.user.knowledge.finance": "none",
        "aihub.user.process.?>": "none",
    }


def test_a_scoped_api_token_caps_the_answers_to_its_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """A page served through a scoped token must offer only what that token can reach, not all the owner can."""
    client = _client(
        monkeypatch,
        role_rules=["aihub.admin.>"],
        token_scope=[_MY_ACCOUNT_SERVICE, "aihub.user.knowledge.handbook"],
    )

    assert _levels(
        client,
        [
            "aihub.user.knowledge.handbook",
            "aihub.admin.knowledge.handbook",
            "aihub.user.knowledge.finance",
            "aihub.user.agent.?>",
        ],
    ) == {
        "aihub.user.knowledge.handbook": "user",
        "aihub.admin.knowledge.handbook": "none",
        "aihub.user.knowledge.finance": "none",
        "aihub.user.agent.?>": "none",
    }


def test_a_sysadmin_holds_admin_beyond_the_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch, role_rules=[], tenant_access_rules=[], is_sys_admin=True)

    assert _levels(client, ["aihub.user.knowledge.finance", "aihub.admin.service.tenant"]) == {
        "aihub.user.knowledge.finance": "admin",
        "aihub.admin.service.tenant": "admin",
    }


def test_a_sysadmin_arriving_through_openwebui_is_answered_without_the_admin_bypass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OpenWebUI's signed headers carry a sysadmin only as far as user access under the ceiling, so the endpoint
    must not report admin rights the guards would refuse."""
    client = _client(
        monkeypatch,
        role_rules=[],
        tenant_access_rules=["aihub.admin.knowledge.handbook"],
        openwebui_sys_admin=True,
    )

    assert _levels(
        client,
        ["aihub.user.knowledge.handbook", "aihub.admin.knowledge.handbook", "aihub.user.knowledge.finance"],
    ) == {
        "aihub.user.knowledge.handbook": "user",
        "aihub.admin.knowledge.handbook": "none",
        "aihub.user.knowledge.finance": "none",
    }


def test_every_answer_is_the_one_the_route_guards_compute(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pins the endpoint to the guards' own resolution, so a reimplementation that drifts from it fails here."""
    role_rules = ["aihub.admin.>"]
    tenant_access_rules = ["aihub.user.agent.>", "aihub.admin.knowledge.handbook.>"]
    permission_templates = [
        "aihub.user.agent.RAGAgent.hr-bot",
        "aihub.admin.agent.RAGAgent.hr-bot",
        "aihub.user.agent.?>",
        "aihub.user.knowledge.handbook.?*",
        "aihub.user.knowledge.handbook.*",
        "aihub.user.knowledge.finance.?>",
        "aihub.user.service.myaccount",
    ]
    client = _client(monkeypatch, role_rules=role_rules, tenant_access_rules=tenant_access_rules)
    access_checker = AccessChecker.from_user(_identity(tenant_access_rules=tenant_access_rules))

    assert _levels(client, permission_templates) == {
        permission_template: AccessMatrixLevel.from_access_level(access_checker.access_level(permission_template))
        for permission_template in permission_templates
    }


def test_a_repeated_template_is_answered_once(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch, role_rules=["aihub.user.agent.>"])

    assert _levels(client, ["aihub.user.agent.?>", "aihub.user.agent.?>"]) == {"aihub.user.agent.?>": "user"}


@pytest.mark.parametrize(
    "invalid_template",
    [
        "aihub.users.agent.RAGAgent",
        "aihub.user.knowledge.{bucket_id}.?*",
        "aihub.user.?>.agent",
        "aihub.user.knowledge.*",
        "aihub.user.agent..hr-bot",
        "aihub.user.agent.>",
    ],
)
def test_an_invalid_template_is_refused_not_answered_none(
    monkeypatch: pytest.MonkeyPatch, invalid_template: str
) -> None:
    """A valid template next to it must not rescue the request, and the error has to name the culprit."""
    client = _client(monkeypatch, role_rules=["aihub.admin.>"])

    response = client.post(ROUTE, json={"permission_templates": ["aihub.user.agent.?>", invalid_template]})

    assert invalid_template in _validation_messages(response)


def test_every_invalid_template_is_named_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A page with several broken templates fixes them in one round trip, not one per request."""
    client = _client(monkeypatch, role_rules=["aihub.admin.>"])
    invalid_templates = ["aihub.user.knowledge.{bucket_id}.?*", "aihub.user.agent.>"]

    response = client.post(ROUTE, json={"permission_templates": ["aihub.user.agent.?>", *invalid_templates]})

    validation_messages = _validation_messages(response)
    assert all(invalid_template in validation_messages for invalid_template in invalid_templates)


@pytest.mark.parametrize(
    "permission_templates",
    [
        [],
        ["aihub.user.agent.?>"] * (MAX_PERMISSION_TEMPLATES + 1),
        ["aihub.user.agent." + "a" * 300],
    ],
    ids=["empty", "too-many", "too-long"],
)
def test_an_unbounded_request_is_refused(monkeypatch: pytest.MonkeyPatch, permission_templates: list[str]) -> None:
    client = _client(monkeypatch, role_rules=["aihub.admin.>"])

    response = client.post(ROUTE, json={"permission_templates": permission_templates})

    assert response.status_code == 422


def test_a_caller_without_the_my_account_service_is_still_answered(monkeypatch: pytest.MonkeyPatch) -> None:
    """A role or ceiling may leave out the my-account service, and the UI must still learn what the caller can do."""
    client = _client(
        monkeypatch,
        role_rules=["aihub.user.agent.>"],
        tenant_access_rules=["aihub.user.agent.>"],
    )

    assert _levels(client, ["aihub.user.agent.?>", _MY_ACCOUNT_SERVICE]) == {
        "aihub.user.agent.?>": "user",
        _MY_ACCOUNT_SERVICE: "none",
    }


def test_a_caller_without_any_access_gets_none_for_every_template(monkeypatch: pytest.MonkeyPatch) -> None:
    """The UI tells this user they have no access yet (#1780), which needs an answer rather than a 403."""
    client = _client(monkeypatch, role_rules=[])

    assert _levels(client, ["aihub.user.agent.?>", "aihub.admin.knowledge.handbook"]) == {
        "aihub.user.agent.?>": "none",
        "aihub.admin.knowledge.handbook": "none",
    }


def test_a_token_not_scoped_to_my_account_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the service gate a token scope is the one limit left on who may ask, so it must still hold."""
    client = _client(monkeypatch, role_rules=["aihub.admin.>"], token_scope=["aihub.user.knowledge.handbook"])

    response = client.post(ROUTE, json={"permission_templates": ["aihub.user.knowledge.handbook"]})

    assert response.status_code == 403
