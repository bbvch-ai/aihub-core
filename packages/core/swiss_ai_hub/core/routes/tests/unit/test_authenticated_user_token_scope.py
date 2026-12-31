"""Routes that skip the role check still hold a scoped API token to its controller's service rule."""

from typing import Annotated

import pytest
from fastapi import FastAPI, Request, Security
from fastapi.testclient import TestClient

from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.routes.controller import Controller
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

SCOPE_HEADER = "X-Test-Scope"


class _ScopedAuthHandler(AuthHandler):
    """Signs in the test user, limited to the comma-separated rules of the scope header when it is present."""

    async def __call__(self, request: Request) -> UserIdentity:
        return await self.authenticate_token("", request)

    async def authenticate_token(self, token: str, request: Request | None = None) -> UserIdentity:
        user = fake_user()
        scope = request.headers.get(SCOPE_HEADER) if request else None
        user.token_scope = None if scope is None else [rule for rule in scope.split(",") if rule]
        return user


class IncidentController(Controller):
    """A controller of the incident service, since ``service_name`` comes from the class name."""

    def __init__(self) -> None:
        super().__init__(auth=_ScopedAuthHandler(), route="/incidents")

        @self.router.get("/")
        async def list_incidents(user: Annotated[UserIdentity, Security(self.authenticated_user())]) -> str:
            return user.id


def _client() -> TestClient:
    app = FastAPI()
    IncidentController().mount(app, runner=None)
    return TestClient(app)


@pytest.mark.parametrize(
    "scope",
    [None, "aihub.admin.>", "aihub.user.service.incident", "aihub.user.service.>"],
    ids=["no scope", "full access", "the service", "every service"],
)
def test_a_token_whose_scope_holds_the_service_passes(scope: str | None) -> None:
    headers = {} if scope is None else {SCOPE_HEADER: scope}

    response = _client().get("/incidents/", headers=headers)

    assert response.status_code == 200, response.text


@pytest.mark.parametrize(
    "scope",
    ["aihub.user.service.agent,aihub.user.agent.RAGAgent.hr-bot", "aihub.user.knowledge.>", ""],
    ids=["one agent", "knowledge only", "empty"],
)
def test_a_token_whose_scope_lacks_the_service_is_refused(scope: str) -> None:
    response = _client().get("/incidents/", headers={SCOPE_HEADER: scope})

    assert response.status_code == 403
    assert "incident-service" in response.json()["detail"]
