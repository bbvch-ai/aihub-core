import hashlib
import json
from io import BytesIO
from typing import Any
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiModBundles, OpenWebuiModHost
from swiss_ai_hub.core.persistence import TenantMetadataEntity
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModEntity
from swiss_ai_hub.core.testing.auth_utils import TestAuthHandler
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_service import OpenWebuiModService

BASE = "/api/v1/admin/openwebui-mods"


class ModTestAuth(TestAuthHandler):
    is_admin = True
    authenticated = True

    async def authenticate_token(self, token_str: str, request: Request | None = None) -> UserIdentity:
        if not self.authenticated:
            raise HTTPException(status_code=401, detail="Authentication required")
        return fake_user(is_sys_admin=self.is_admin)


def install_mod(
    client: TestClient,
    source: bytes,
    publication: bytes,
    mod_id: str = "chat-tools",
    *,
    backend_targets: dict[str, dict[str, Any]] | None = None,
    **changes: Any,
) -> str:
    with ZipFile(BytesIO(source)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(files["mod.json"])
    manifest.update(id=mod_id, **changes)
    files["mod.json"] = json.dumps(manifest).encode()
    source = OpenWebuiModBundles.zip(files)
    with ZipFile(BytesIO(publication)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    metadata = json.loads(files["publication.json"])
    metadata["source_revision"] = hashlib.sha256(source).hexdigest()
    if backend_targets is not None:
        metadata["backend_targets"] = backend_targets
    files["publication.json"] = json.dumps(metadata).encode()
    with patch.object(OpenWebuiModService, "_compile", AsyncMock(return_value=OpenWebuiModBundles.zip(files))):
        response = client.post(
            BASE + "/install?replace=true", content=source, headers={"content-type": "application/zip"}
        )
    assert response.status_code == 200, response.text
    return OpenWebuiModEntity.find_mod(mod_id).publication


def install_live_global_mod(
    client: TestClient,
    source: bytes,
    publication: bytes,
    host: OpenWebuiModHost,
    mod_id: str = "chat-tools",
    **changes: Any,
) -> str:
    target = "open_webui.utils.middleware:process_chat_payload"
    fingerprint = {"source_hash": "a" * 64, "signature": "(request, form_data, user)"}
    host.callables[target] = fingerprint
    return install_mod(
        client,
        source,
        publication,
        mod_id,
        backend_overrides={target: "handle"},
        backend_targets={target: fingerprint},
        **changes,
    )


# Read before the package's autouse tenant mocks replace it, so these tests reach the stored tenants.
STORED_METADATA = TenantMetadataEntity.get_metadata_by_tenant_id


def stored_tenant(client: TestClient, tenant_id: str = "one") -> TenantMetadataEntity:
    return client.portal.call(STORED_METADATA, tenant_id)


def raw_tenants(client: TestClient) -> list[dict[str, Any]]:
    return client.portal.call(_raw_tenants)


async def _raw_tenants() -> list[dict[str, Any]]:
    return await TenantMetadataEntity.get_pymongo_collection().find().sort("_id").to_list()
