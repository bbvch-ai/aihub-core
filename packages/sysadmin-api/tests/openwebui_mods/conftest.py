import hashlib
import json
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from zipfile import ZipFile

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from mongoengine import connect, disconnect
from starlette.applications import Starlette
from swiss_ai_hub.core.auth import KeycloakAdminService
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiModBundles, OpenWebuiModHost
from swiss_ai_hub.core.persistence import BeanieInitializer, TenantMetadataEntity
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModEntity, OpenWebuiModGlobalEntity

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_controller import OpenWebuiModController
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_internal_controller import (
    OpenWebuiModInternalController,
)
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_service import OpenWebuiModService
from swiss_ai_hub.sysadmin_api.sysadmin_runner import SysadminApiRunner
from tests.openwebui_mods.helpers import STORED_METADATA, ModTestAuth
from tests.openwebui_mods.mod_test_redis import ModTestRedis


@asynccontextmanager
async def _beanie_only(_: Starlette) -> AsyncIterator[None]:
    """Tenant metadata is a Beanie document; the rest of the sysadmin lifespan (NATS, Redis, S3) is stubbed here."""
    beanie_client = BeanieInitializer.create_client()
    await BeanieInitializer.initialize(beanie_client)
    yield
    await beanie_client.close()


@pytest.fixture
def storage() -> MagicMock:
    client = MagicMock()
    objects: dict[str, bytes] = {}

    def put_object(**kwargs: Any) -> None:
        objects[str(kwargs["Key"])] = bytes(kwargs["Body"])

    def get_object(**kwargs: Any) -> dict[str, BytesIO]:
        key = str(kwargs["Key"])
        if key not in objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": BytesIO(objects[key])}

    client.put_object.side_effect = put_object
    client.get_object.side_effect = get_object
    client.get_paginator.return_value.paginate.side_effect = lambda **kwargs: [
        {"Contents": [{"Key": key} for key in objects]}
    ]

    def delete_objects(**kwargs: Any) -> dict[str, Any]:
        for item in kwargs["Delete"]["Objects"]:
            objects.pop(item["Key"], None)
        return {}

    client.delete_objects.side_effect = delete_objects
    client.objects = objects
    return client


@pytest.fixture
def redis() -> ModTestRedis:
    return ModTestRedis()


@pytest.fixture
def internal_headers(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    monkeypatch.setenv("OPENWEBUI_SCIM_TOKEN", "mod-test-service-token")
    return {"Authorization": "Bearer mod-test-service-token"}


@pytest.fixture
def auth() -> ModTestAuth:
    return ModTestAuth()


@pytest.fixture
def host() -> OpenWebuiModHost:
    compatibility = Path(__file__).resolve().parents[4] / "infra/deployment/docker/open-webui/mods/compatibility.json"
    return OpenWebuiModHost(compatibility=json.loads(compatibility.read_text()), components={"src/lib/Menu.svelte"})


@pytest.fixture
def client(
    storage: MagicMock,
    redis: ModTestRedis,
    auth: ModTestAuth,
    host: OpenWebuiModHost,
    publication: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient]:
    connect(db=AIHubSettings().MONGO_MAIN_DB_NAME, host=MongoSettings().CONNECTION_STRING.get_secret_value())
    OpenWebuiModEntity.drop_collection()
    OpenWebuiModGlobalEntity.drop_collection()
    monkeypatch.setattr(OpenWebuiModService, "get_host", AsyncMock(return_value=host))
    monkeypatch.setattr(OpenWebuiModService, "_compile", AsyncMock(return_value=publication))
    runner = SysadminApiRunner()
    runner.mount(
        OpenWebuiModController(auth=auth)
        .get_host()
        .catalog()
        .inspect()
        .install()
        .get_configuration()
        .replace_configuration()
        .get_builtins()
        .install_builtin()
        .global_configuration(),
        OpenWebuiModInternalController(auth=auth).global_configuration().archives().workers(),
    )
    runner._api_app.state.s3_client = storage
    runner._api_app.state.redis = redis
    app = runner.create_app()
    app.router.lifespan_context = _beanie_only
    with TestClient(app) as test_client:
        yield test_client
        test_client.portal.call(TenantMetadataEntity.delete_all)
    OpenWebuiModEntity.drop_collection()
    OpenWebuiModGlobalEntity.drop_collection()
    disconnect()


@pytest.fixture
def archive() -> bytes:
    manifest = {
        "format": 1,
        "id": "chat-tools",
        "name": "Chat tools",
        "version": "1.0.0",
        "replacements": {"src/lib/Menu.svelte": "frontend/Menu.svelte"},
        "backend": "backend/mod.py",
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w") as zipped:
        zipped.writestr("mod.json", json.dumps(manifest))
        zipped.writestr("frontend/Menu.svelte", "<button>Settings</button>")
        zipped.writestr("backend/mod.py", "raise RuntimeError('Upload must never execute source')")
    return buffer.getvalue()


@pytest.fixture
def publication(archive: bytes, host: OpenWebuiModHost) -> bytes:
    metadata = {
        "format": 1,
        "source_revision": hashlib.sha256(archive).hexdigest(),
        "compatibility": host.compatibility.model_dump(),
        "replacements": {"src/lib/Menu.svelte": "frontend/frontend/Menu.svelte.mjs"},
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w") as zipped:
        zipped.writestr("publication.json", json.dumps(metadata))
        zipped.writestr("files/frontend/frontend/Menu.svelte.mjs", "export default function Menu() {}")
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def bundled_packages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    directory = tmp_path / "bundled"
    for name, mod_id in (("default-example", "builtin-default"), ("optional-example", "builtin-optional")):
        manifest = {
            "format": 1,
            "id": mod_id,
            "name": name,
            "version": "1",
            "frontend": "frontend.js",
            "default_settings": {"text": {"en": "Default fixture text"}},
        }
        package = directory / name
        package.mkdir(parents=True)
        (package / "mod.json").write_text(json.dumps(manifest))
        (package / "frontend.js").write_text("export function activate() {}")
    monkeypatch.setattr(OpenWebuiModBundles, "directory", staticmethod(lambda: directory))
    monkeypatch.setenv("OPENWEBUI_MODS_DEFAULTS", '["builtin-default"]')


async def _seed_tenants() -> None:
    await TenantMetadataEntity.delete_all()
    for tenant_id in ("one", "two"):
        await TenantMetadataEntity.create_tenant_metadata(tenant_id, tenant_id, access_rules=["aihub.user.>"])


@pytest.fixture
def tenants(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    client.portal.call(_seed_tenants)
    monkeypatch.setattr(TenantMetadataEntity, "get_metadata_by_tenant_id", STORED_METADATA)
    monkeypatch.setattr(KeycloakAdminService, "get_tenant_group", AsyncMock())
