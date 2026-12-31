import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier, Event
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from zipfile import ZipFile

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException
from fastapi.testclient import TestClient
from swiss_ai_hub.core.infrastructure.openwebui import (
    OpenWebuiModBundles,
    OpenWebuiModHost,
    OpenWebuiModPackage,
    OpenWebuiModStore,
)
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModEntity
from swiss_ai_hub.core.testing.auth_utils import TEST_USER_OID

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_service import OpenWebuiModService
from tests.openwebui_mods.helpers import BASE, ModTestAuth, install_mod

ZIP = {"content-type": "application/zip"}


def test_inspection_is_ephemeral_and_install_has_one_record(
    client: TestClient, archive: bytes, storage: MagicMock
) -> None:
    preview = client.post(BASE + "/inspect", content=archive, headers=ZIP)
    assert preview.status_code == 200, preview.text
    assert preview.json()["installed_version"] is None
    assert client.get(BASE + "/catalog").json() == []
    storage.put_object.assert_not_called()
    installed = client.post(BASE + "/install", content=archive, headers=ZIP)
    assert installed.status_code == 200, installed.text
    assert installed.json()["source_revision"] == hashlib.sha256(archive).hexdigest()
    assert client.get(BASE + "/catalog").json() == [installed.json()]
    assert client.post(BASE + "/inspect", content=archive, headers=ZIP).json()["installed_version"] == "1.0.0"
    assert client.post(BASE + "/install", content=archive, headers=ZIP).status_code == 409
    assert client.post(BASE + "/install?replace=true", content=archive, headers=ZIP).status_code == 200
    assert OpenWebuiModEntity.objects.count() == 1


def test_install_uses_the_authenticated_admin_without_authenticating_twice(
    client: TestClient, auth: ModTestAuth, archive: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    authenticate = AsyncMock(wraps=auth.authenticate_token)
    monkeypatch.setattr(auth, "authenticate_token", authenticate)
    response = client.post(BASE + "/install", content=archive, headers=ZIP)
    assert response.status_code == 200, response.text
    assert OpenWebuiModEntity.objects.get(mod_id=response.json()["manifest"]["id"]).installed_by == TEST_USER_OID
    authenticate.assert_awaited_once()


def test_concurrent_first_install_does_not_replace_another_administrators_package(
    client: TestClient, archive: bytes, publication: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = dict(OpenWebuiModPackage.from_zip(archive).files)
    files["mod.json"] = json.dumps({**json.loads(files["mod.json"]), "version": "2.0.0"}).encode()
    sources = [archive, OpenWebuiModBundles.zip(files)]

    def compile_source(content: bytes) -> bytes:
        with ZipFile(BytesIO(publication)) as zipped:
            files = {name: zipped.read(name) for name in zipped.namelist()}
        metadata = json.loads(files["publication.json"])
        metadata["source_revision"] = hashlib.sha256(content).hexdigest()
        files["publication.json"] = json.dumps(metadata).encode()
        return OpenWebuiModBundles.zip(files)

    monkeypatch.setattr(OpenWebuiModService, "_compile", AsyncMock(side_effect=compile_source))
    barrier, install = Barrier(2), OpenWebuiModEntity.install

    def synchronized_install(*args: Any, **kwargs: Any) -> OpenWebuiModEntity:
        barrier.wait(timeout=10)
        return install(*args, **kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as threads:
        patch.setattr(OpenWebuiModEntity, "install", synchronized_install)
        responses = list(
            threads.map(lambda content: client.post(BASE + "/install", content=content, headers=ZIP), sources)
        )
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response.json() for response in responses if response.status_code == 200)
    assert client.get(BASE + "/catalog").json() == [winner]
    assert OpenWebuiModEntity.objects.count() == 1
    other = next(content for content in sources if hashlib.sha256(content).hexdigest() != winner["source_revision"])
    replacement = client.post(BASE + "/install?replace=true", content=other, headers=ZIP)
    assert replacement.status_code == 200
    assert replacement.json()["source_revision"] == hashlib.sha256(other).hexdigest()
    assert client.get(BASE + "/catalog").json() == [replacement.json()]


@pytest.mark.parametrize("is_admin, authenticated, status", [(False, True, 403), (True, False, 401)])
@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/catalog"),
        ("GET", "/host"),
        ("GET", "/builtins"),
        ("POST", "/builtins/builtin-default/install"),
        ("POST", "/inspect"),
        ("POST", "/install"),
        ("GET", "/tenants/one"),
        ("PUT", "/tenants/one"),
        ("GET", "/global"),
        ("PUT", "/global"),
        ("POST", "/global/reconcile"),
        ("POST", "/global/restart?version=0"),
    ],
)
def test_all_endpoints_require_sysadmin(
    client: TestClient,
    auth: ModTestAuth,
    storage: MagicMock,
    is_admin: bool,
    authenticated: bool,
    status: int,
    method: str,
    path: str,
) -> None:
    auth.is_admin, auth.authenticated = is_admin, authenticated
    assert client.request(method, BASE + path, content=b"invalid source").status_code == status
    assert storage.mock_calls == []
    OpenWebuiModService.get_host.assert_not_awaited()


@pytest.mark.parametrize("suffix", ["inspect", "install"])
@pytest.mark.parametrize(
    "content, content_type, status",
    [
        (b"invalid zip", "application/zip", 422),
        (b"", "application/zip", 422),
        (b"invalid", "text/plain", 415),
    ],
)
def test_invalid_upload_has_no_catalog_entry(
    client: TestClient, storage: MagicMock, content: bytes, content_type: str, status: int, suffix: str
) -> None:
    assert (
        client.post(BASE + "/" + suffix, content=content, headers={"content-type": content_type}).status_code == status
    )
    assert storage.mock_calls == []
    assert OpenWebuiModEntity.objects.count() == 0


@pytest.mark.parametrize("declared_length", [None, "1", "1000"])
def test_upload_limit_handles_unreliable_content_length(
    client: TestClient, storage: MagicMock, monkeypatch: pytest.MonkeyPatch, declared_length: str | None
) -> None:
    monkeypatch.setattr(OpenWebuiModPackage, "MAX_ARCHIVE_BYTES", 256)
    headers = dict(ZIP)
    if declared_length:
        headers["content-length"] = declared_length
    for suffix in ["inspect", "install"]:
        assert (
            client.post(BASE + "/" + suffix, content=iter([b"x" * 200, b"x" * 200]), headers=headers).status_code == 413
        )
    assert storage.mock_calls == []


@pytest.mark.parametrize("existing", [False, True])
def test_failed_compilation_preserves_installed_package(
    client: TestClient, archive: bytes, publication: bytes, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    if existing:
        install_mod(client, archive, publication)
    previous = client.get(BASE + "/catalog").json()
    monkeypatch.setattr(OpenWebuiModService, "_compile", AsyncMock(side_effect=HTTPException(422, "Invalid Svelte")))
    response = client.post(BASE + "/install?replace=true", content=archive, headers=ZIP)
    assert response.status_code == 422
    assert client.get(BASE + "/catalog").json() == previous


@pytest.mark.parametrize("failure", ["source", "compiled", "metadata"])
def test_failed_storage_preserves_old_package_and_retains_uploaded_archives(
    client: TestClient,
    archive: bytes,
    publication: bytes,
    storage: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    install_mod(client, archive, publication)
    previous = client.get(BASE + "/catalog").json()
    objects = dict(storage.objects)
    original = storage.put_object.side_effect

    def put(**kwargs):
        if kwargs["Key"].startswith("sources/" if failure == "source" else "publications/"):
            raise RuntimeError("storage unavailable")
        return original(**kwargs)

    if failure == "metadata":
        monkeypatch.setattr(OpenWebuiModEntity, "install", MagicMock(side_effect=RuntimeError("storage unavailable")))
    else:
        storage.put_object.side_effect = put
    with pytest.raises(RuntimeError, match="storage unavailable"):
        install_mod(client, archive, publication, version="2")
    assert client.get(BASE + "/catalog").json() == previous
    assert objects.items() <= storage.objects.items()
    assert len(storage.objects) == len(objects) + {"source": 0, "compiled": 1, "metadata": 2}[failure]
    storage.delete_objects.assert_not_called()


def test_replacement_keeps_old_archives_available_to_committed_snapshots(
    client: TestClient, archive: bytes, publication: bytes, storage: MagicMock
) -> None:
    first = install_mod(client, archive, publication)
    old = set(storage.objects)
    second = install_mod(client, archive, publication, version="2")
    assert first != second
    assert old <= storage.objects.keys()
    assert len(storage.objects) == 4
    assert len(client.get(BASE + "/catalog").json()) == 1
    assert install_mod(client, archive, publication) == first
    assert old <= storage.objects.keys()
    assert len(storage.objects) == 4
    storage.delete_objects.assert_not_called()


def test_repeated_install_never_deletes_archives(
    client: TestClient, archive: bytes, publication: bytes, storage: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_mod(client, archive, publication)
    with monkeypatch.context() as patch:
        patch.setattr(storage, "delete_objects", MagicMock(side_effect=RuntimeError("offline")))
        installed = install_mod(client, archive, publication, version="2")
        assert len(storage.objects) == 4
        assert OpenWebuiModEntity.objects.get(mod_id="chat-tools").publication == installed
    install_mod(client, archive, publication, version="2")
    assert len(storage.objects) == 4
    storage.delete_objects.assert_not_called()


def test_concurrent_install_keeps_archives_uploaded_before_another_catalog_commit(
    client: TestClient, archive: bytes, publication: bytes, storage: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    uploaded, continue_commit = Event(), Event()
    install = OpenWebuiModEntity.install

    def pause_before_commit(source, compiled, installed_by, archive_bytes, *, replace):
        if source.manifest.id == "waiting-mod":
            uploaded.set()
            assert continue_commit.wait(timeout=10)
        return install(source, compiled, installed_by, archive_bytes, replace=replace)

    monkeypatch.setattr(OpenWebuiModEntity, "install", pause_before_commit)
    with ThreadPoolExecutor(max_workers=1) as threads:
        waiting = threads.submit(install_mod, client, archive, publication, mod_id="waiting-mod")
        assert uploaded.wait(timeout=10)
        try:
            install_mod(client, archive, publication, mod_id="other-mod")
        finally:
            continue_commit.set()
        waiting.result()
    assert OpenWebuiModEntity.objects.count() == 2
    for installed in OpenWebuiModEntity.installed():
        assert f"sources/{installed.source_revision}.zip" in storage.objects
        assert f"publications/{installed.publication}.zip" in storage.objects
    storage.delete_objects.assert_not_called()


def test_new_bucket_remains_private(client: TestClient, archive: bytes, storage: MagicMock) -> None:
    storage.head_bucket.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadBucket")
    storage.create_bucket.side_effect = ClientError({"Error": {"Code": "BucketAlreadyOwnedByYou"}}, "CreateBucket")
    assert client.post(BASE + "/install", content=archive, headers=ZIP).status_code == 200
    storage.put_bucket_policy.assert_not_called()
    storage.put_bucket_cors.assert_not_called()
    assert "ACL" not in storage.put_object.call_args.kwargs


def test_store_reads_verify_hash_and_close_stream(client: TestClient, archive: bytes, storage: MagicMock) -> None:
    assert client.post(BASE + "/install", content=archive, headers=ZIP).status_code == 200
    body = BytesIO(b"corrupt")
    storage.get_object.side_effect = lambda **kwargs: {"Body": body}
    with pytest.raises(RuntimeError, match="integrity check"):
        asyncio.run(OpenWebuiModStore(storage).read_archive(hashlib.sha256(archive).hexdigest()))
    assert body.closed


def test_host_change_rejects_stale_compilation_and_keeps_installed(
    client: TestClient, archive: bytes, host: OpenWebuiModHost
) -> None:
    assert client.post(BASE + "/install", content=archive, headers=ZIP).status_code == 200
    previous = client.get(BASE + "/catalog").json()
    host.compatibility = host.compatibility.model_copy(update={"source_commit": "b" * 40})
    assert client.post(BASE + "/install?replace=true", content=archive, headers=ZIP).status_code == 422
    assert client.get(BASE + "/catalog").json() == previous


def test_global_reconciliation_failure_is_reported_as_installed_with_warning(
    client: TestClient, archive: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_global_service import OpenWebuiModGlobalService

    monkeypatch.setattr(
        OpenWebuiModGlobalService, "reconcile", AsyncMock(side_effect=RuntimeError("Control unavailable"))
    )
    response = client.post(BASE + "/install", content=archive, headers=ZIP)
    assert response.status_code == 200, response.text
    assert any("Installed, but global activation" in warning for warning in response.json()["warnings"])
    assert OpenWebuiModEntity.find_mod("chat-tools") is not None
