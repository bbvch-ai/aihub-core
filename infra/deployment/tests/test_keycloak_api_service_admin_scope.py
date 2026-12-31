"""API service account: since Keycloak 26.8.2 the Admin REST API refuses tokens without the built-in kc-admin-api
client scope, and Keycloak's migration assigns it only to admin-cli and security-admin-console. Without it every user,
group and identity-provider lookup of the API gets a 401.

Run with: uv run pytest infra/deployment/tests/test_keycloak_api_service_admin_scope.py
"""

import json
import re
import sys
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

DEPLOYMENT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOYMENT_DIR))

import generate_compose  # noqa: E402

ENV = Environment(
    loader=FileSystemLoader(DEPLOYMENT_DIR),
    keep_trailing_newline=True,
    autoescape=select_autoescape(),
)
STAGES = ["dev", "local", "build", "nightly", "latest"]
ADMIN_API_SCOPE = "kc-admin-api"


def _render_realm(stage: str, tmp_path: Path) -> dict:
    context = {"stage": stage, "gpu_enabled": False, **generate_compose.load_config()}
    output_path = tmp_path / f"aihub-realm.{stage}.json"
    generate_compose.generate_keycloak_realm(ENV, context, output_path)
    return json.loads(output_path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("stage", STAGES)
def test_api_service_tokens_carry_the_admin_api_scope(stage: str, tmp_path: Path) -> None:
    realm = _render_realm(stage, tmp_path)
    api_service = next(client for client in realm["clients"] if client["clientId"] == "aihub-api-service")

    assert ADMIN_API_SCOPE in api_service["defaultClientScopes"]


@pytest.mark.parametrize("stage", STAGES)
def test_admin_api_scope_is_left_to_keycloak(stage: str, tmp_path: Path) -> None:
    """Keycloak creates kc-admin-api with its own audience mapper; a copy in the managed scopes would replace it."""
    realm = _render_realm(stage, tmp_path)

    assert ADMIN_API_SCOPE not in {scope["name"] for scope in realm["clientScopes"]}


def test_entrypoint_grants_the_scope_to_the_same_client_as_the_realm(tmp_path: Path) -> None:
    """The realm import drops the reference (Keycloak creates the scope afterwards), and keycloak-config may not run,
    so the entrypoint assigns the scope after every start."""
    context = {"stage": "default", "gpu_enabled": False, **generate_compose.load_config()}
    entrypoint = ENV.get_template("templates/configs/keycloak-entrypoint.sh.j2").render(context)
    clients_with_the_scope = {
        client["clientId"]
        for client in _render_realm("latest", tmp_path)["clients"]
        if ADMIN_API_SCOPE in client.get("defaultClientScopes", [])
    }

    client_id = re.search(r"^API_SERVICE_CLIENT_ID=(\S+)$", entrypoint, re.MULTILINE).group(1)
    assert client_id in clients_with_the_scope
    assert re.search(rf"^ADMIN_API_SCOPE={ADMIN_API_SCOPE}$", entrypoint, re.MULTILINE)
    assert re.search(r"^  grant_api_service_admin_api_scope$", entrypoint, re.MULTILINE)
