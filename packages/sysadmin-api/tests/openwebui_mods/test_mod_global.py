import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiModHost
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModEntity, OpenWebuiModGlobalEntity

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_service import OpenWebuiModService
from tests.openwebui_mods.helpers import BASE, ModTestAuth, install_live_global_mod, install_mod
from tests.openwebui_mods.mod_test_redis import ModTestRedis

INTERNAL = "/api/v1/internal/openwebui-mods"


def save(client: TestClient, mods: list[dict[str, Any]], version: int = 0) -> dict[str, Any]:
    response = client.put(BASE + "/global", json={"version": version, "mods": mods})
    assert response.status_code == 200, response.text
    return response.json()


def test_global_controls_require_sysadmin_before_loading_state(client: TestClient, auth: ModTestAuth) -> None:
    auth.is_admin = False
    for method, path, body in [
        ("GET", "/global", None),
        ("PUT", "/global", {"mods": []}),
        ("POST", "/global/reconcile", None),
        ("POST", "/global/restart?version=0", None),
    ]:
        assert client.request(method, BASE + path, json=body).status_code == 403
    assert OpenWebuiModGlobalEntity.objects.count() == 0
    OpenWebuiModService.get_host.assert_not_awaited()


def test_startup_save_is_pending_until_idempotent_activation(
    client: TestClient, archive: bytes, publication: bytes, internal_headers: dict[str, str]
) -> None:
    revision = install_mod(client, archive, publication, backend_restart_required=True)
    selection = {"mod_id": "chat-tools", "enabled": True, "settings": {"label": "Global"}}
    state = save(client, [selection])
    assert state == {
        "configuration": {"version": 1, "mods": [selection]},
        "committed_version": 0,
        "startup_epoch": 0,
        "restart_required": True,
        "workers": [],
    }
    assert client.get(INTERNAL + "/global", headers=internal_headers).json() == {
        "configuration": {"version": 0, "mods": []},
        "startup_epoch": 0,
    }
    first = client.post(BASE + "/global/restart?version=1")
    second = client.post(BASE + "/global/restart?version=1")
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json() == {"status": "committed", "version": 1, "startup_epoch": 1}
    committed = client.get(INTERNAL + "/global", headers=internal_headers).json()
    assert committed["configuration"]["mods"] == [{**selection, "publication": revision, "has_backend": True}]
    assert committed["startup_epoch"] == 1
    assert client.get(BASE + "/global").json()["restart_required"] is False
    assert client.put(BASE + "/global", json={"version": 0, "mods": []}).status_code == 409
    assert client.post(BASE + "/global/restart?version=0").status_code == 409


def test_empty_activation_does_not_increment_startup_epoch(client: TestClient) -> None:
    assert client.post(BASE + "/global/restart?version=0").json()["startup_epoch"] == 0
    assert OpenWebuiModGlobalEntity.current().revision == 0


def test_redis_outage_does_not_prevent_recovery_or_misreport_a_successful_save(
    client: TestClient,
    archive: bytes,
    publication: bytes,
    redis: ModTestRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    monkeypatch.setattr(redis, "scan_iter", MagicMock(side_effect=RedisConnectionError("fixture outage")))
    state = save(client, [{"mod_id": "chat-tools"}])
    assert state["configuration"]["version"] == 1
    assert state["workers"] == []
    assert client.post(BASE + "/global/restart?version=1").json()["startup_epoch"] == 1
    state = client.get(BASE + "/global").json()
    assert state["committed_version"] == 1
    assert state["workers"] == []
    state = save(client, [], version=1)
    assert state["configuration"]["version"] == 2
    assert client.post(BASE + "/global/restart?version=2").json()["startup_epoch"] == 2


def test_ordinary_changes_apply_immediately_without_startup_epoch_change(
    client: TestClient, archive: bytes, publication: bytes, internal_headers: dict[str, str], host: OpenWebuiModHost
) -> None:
    install_live_global_mod(client, archive, publication, host)
    selection = {"mod_id": "chat-tools", "enabled": True, "settings": {"label": "First"}}
    state = save(client, [selection])
    assert state["committed_version"] == 1
    assert state["startup_epoch"] == 0
    assert state["restart_required"] is False
    selection["settings"] = {"label": "Second"}
    state = save(client, [selection], version=1)
    assert state["committed_version"] == 2
    assert state["startup_epoch"] == 0
    committed = client.get(INTERNAL + "/global", headers=internal_headers).json()
    assert committed["configuration"]["mods"][0]["settings"] == {"label": "Second"}


@pytest.mark.parametrize("remove", [False, True])
def test_disable_or_clear_recovers_when_every_openwebui_host_is_down(
    client: TestClient,
    archive: bytes,
    publication: bytes,
    internal_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    remove: bool,
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    save(client, [{"mod_id": "chat-tools", "enabled": True}])
    assert client.post(BASE + "/global/restart?version=1").status_code == 202
    offline = AsyncMock(side_effect=HTTPException(503, "Every Open WebUI worker is down"))
    monkeypatch.setattr(OpenWebuiModService, "get_host", offline)
    mods = [] if remove else [{"mod_id": "chat-tools", "enabled": False}]
    state = save(client, mods, version=1)
    assert state["restart_required"] is True
    assert state["committed_version"] == 1
    assert client.post(BASE + "/global/restart?version=2").json()["startup_epoch"] == 2
    committed = client.get(INTERNAL + "/global", headers=internal_headers).json()
    assert committed["configuration"]["version"] == 2
    assert all(not mod["enabled"] for mod in committed["configuration"]["mods"])
    offline.assert_not_awaited()


@pytest.mark.parametrize("kind", ["sources", "publications"])
@pytest.mark.parametrize("missing", [False, True])
def test_disable_recovers_without_reading_broken_archives(
    client: TestClient,
    archive: bytes,
    publication: bytes,
    storage: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    missing: bool,
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    save(client, [{"mod_id": "chat-tools"}])
    client.post(BASE + "/global/restart?version=1")
    installed = OpenWebuiModEntity.find_mod("chat-tools")
    revision = installed.source_revision if kind == "sources" else installed.publication
    key = f"{kind}/{revision}.zip"
    original = storage.objects.pop(key)
    if not missing:
        storage.objects[key] = b"corrupt archive"
    storage.get_object.reset_mock()
    offline = AsyncMock(side_effect=HTTPException(503, "Every Open WebUI worker is down"))
    monkeypatch.setattr(OpenWebuiModService, "get_host", offline)

    state = save(client, [{"mod_id": "chat-tools", "enabled": False}], version=1)
    assert state["restart_required"] is True
    storage.get_object.assert_not_called()
    assert client.post(BASE + "/global/restart?version=2").json()["startup_epoch"] == 2
    offline.assert_not_awaited()

    enabled = {"version": 2, "mods": [{"mod_id": "chat-tools", "enabled": True}]}
    with pytest.raises(ClientError if missing else RuntimeError):
        client.put(BASE + "/global", json=enabled)
    assert client.get(BASE + "/global").json()["configuration"]["version"] == 2
    storage.objects[key] = original
    assert client.put(BASE + "/global", json=enabled).status_code == 503
    offline.assert_awaited_once()


def test_pending_settings_can_be_rolled_back_without_a_running_host(
    client: TestClient, archive: bytes, publication: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    original = {"mod_id": "chat-tools", "enabled": True, "settings": {"label": "Original"}}
    save(client, [original])
    client.post(BASE + "/global/restart?version=1")
    offline = AsyncMock(side_effect=HTTPException(503, "Every Open WebUI worker is down"))
    monkeypatch.setattr(OpenWebuiModService, "get_host", offline)
    changed = {**original, "settings": {"label": "Pending"}}
    pending = save(client, [changed], version=1)
    assert pending["restart_required"] is True
    rolled_back = save(client, [original], version=2)
    assert rolled_back["configuration"] == {"version": 3, "mods": [original]}
    assert rolled_back["committed_version"] == 3
    assert rolled_back["startup_epoch"] == 1
    assert rolled_back["restart_required"] is False
    offline.assert_not_awaited()


def test_pending_selection_removal_can_be_cancelled_using_committed_archive(
    client: TestClient, archive: bytes, publication: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    selection = {"mod_id": "chat-tools", "enabled": True}
    save(client, [selection])
    client.post(BASE + "/global/restart?version=1")
    save(client, [], version=1)
    offline = AsyncMock(side_effect=HTTPException(503, "Every Open WebUI worker is down"))
    monkeypatch.setattr(OpenWebuiModService, "get_host", offline)
    restored = save(client, [selection], version=2)
    assert restored["committed_version"] == 3
    assert restored["startup_epoch"] == 1
    assert restored["restart_required"] is False
    offline.assert_not_awaited()


def test_new_enabled_publication_still_requires_compatible_host(
    client: TestClient, archive: bytes, publication: bytes, host: OpenWebuiModHost
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    host.compatibility = host.compatibility.model_copy(update={"source_commit": "b" * 40})
    response = client.put(BASE + "/global", json={"mods": [{"mod_id": "chat-tools", "enabled": True}]})
    assert response.status_code == 409
    assert response.json()["detail"].startswith("Reinstall 'chat-tools' for this Open WebUI host: ")
    assert client.get(BASE + "/global").json()["configuration"]["version"] == 0


def test_disabled_new_selection_does_not_need_a_running_host(
    client: TestClient, archive: bytes, publication: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    offline = AsyncMock(side_effect=HTTPException(503, "Every Open WebUI worker is down"))
    monkeypatch.setattr(OpenWebuiModService, "get_host", offline)
    state = save(client, [{"mod_id": "chat-tools", "enabled": False}])
    assert state["committed_version"] == 1
    assert state["startup_epoch"] == 0
    assert state["restart_required"] is False
    offline.assert_not_awaited()
    response = client.put(BASE + "/global", json={"version": 1, "mods": [{"mod_id": "chat-tools", "enabled": True}]})
    assert response.status_code == 503


def test_catalog_scope_change_preserves_committed_startup_metadata(
    client: TestClient, archive: bytes, publication: bytes, internal_headers: dict[str, str], host: OpenWebuiModHost
) -> None:
    old = install_mod(client, archive, publication, backend_restart_required=True)
    selection = {"mod_id": "chat-tools", "enabled": True, "settings": {"label": "Global"}}
    save(client, [selection])
    client.post(BASE + "/global/restart?version=1")
    new = install_live_global_mod(client, archive, publication, host, version="2")
    assert old != new
    state = client.get(BASE + "/global").json()
    assert state["configuration"] == {"version": 2, "mods": [selection]}
    assert state["committed_version"] == 1
    assert state["restart_required"] is True
    committed = client.get(INTERNAL + "/global", headers=internal_headers).json()
    assert committed["configuration"]["mods"][0]["publication"] == old
    assert json.loads(OpenWebuiModGlobalEntity.current().desired_json)["mods"][0]["publication"] == new
    assert client.get(BASE + "/catalog").json()[0]["scopes"] == ["tenant", "global"]


def test_startup_classification_comes_from_immutable_source_not_mutable_catalog(
    client: TestClient, archive: bytes, publication: bytes
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    installed = OpenWebuiModEntity.find_mod("chat-tools")
    manifest = json.loads(installed.manifest_json)
    manifest["backend_restart_required"] = False
    OpenWebuiModEntity.objects(mod_id="chat-tools").update_one(set__manifest_json=json.dumps(manifest))
    state = save(client, [{"mod_id": "chat-tools", "enabled": True}])
    assert state["restart_required"] is True
    assert state["committed_version"] == 0


def test_pending_startup_change_holds_the_complete_desired_configuration(
    client: TestClient, archive: bytes, publication: bytes, internal_headers: dict[str, str], host: OpenWebuiModHost
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    install_live_global_mod(client, archive, publication, host, mod_id="ordinary-mod")
    save(client, [{"mod_id": "ordinary-mod", "settings": {"label": "Before"}}])
    desired = [
        {"mod_id": "ordinary-mod", "settings": {"label": "After"}},
        {"mod_id": "chat-tools", "enabled": True},
    ]
    state = save(client, desired, version=1)
    assert state["committed_version"] == 1
    committed = client.get(INTERNAL + "/global", headers=internal_headers).json()
    assert len(committed["configuration"]["mods"]) == 1
    assert committed["configuration"]["mods"][0]["settings"] == {"label": "Before"}
    client.post(BASE + "/global/restart?version=2")
    committed = client.get(INTERNAL + "/global", headers=internal_headers).json()
    assert len(committed["configuration"]["mods"]) == 2
    assert committed["configuration"]["mods"][0]["settings"] == {"label": "After"}


def test_enabled_non_global_package_is_rejected_but_disabled_selection_is_allowed(
    client: TestClient, archive: bytes, publication: bytes
) -> None:
    install_mod(client, archive, publication)
    response = client.put(BASE + "/global", json={"mods": [{"mod_id": "chat-tools", "enabled": True}]})
    assert response.status_code == 422
    assert "no global backend" in response.json()["detail"]
    state = save(client, [{"mod_id": "chat-tools", "enabled": False}])
    assert state["committed_version"] == 1


def test_reconcile_does_not_replace_global_snapshot_with_non_global_code(
    client: TestClient, archive: bytes, publication: bytes, internal_headers: dict[str, str]
) -> None:
    old = install_mod(client, archive, publication, backend_restart_required=True)
    save(client, [{"mod_id": "chat-tools"}])
    client.post(BASE + "/global/restart?version=1")
    install_mod(client, archive, publication, version="2")
    response = client.post(BASE + "/global/reconcile")
    assert response.status_code == 422
    state = client.get(INTERNAL + "/global", headers=internal_headers).json()
    assert state["configuration"]["mods"][0]["publication"] == old
    assert state["configuration"]["version"] == 1
    assert save(client, [{"mod_id": "chat-tools", "enabled": False}], version=1)["restart_required"] is True


def test_global_reconcile_is_read_only_without_selected_mods(client: TestClient) -> None:
    response = client.post(BASE + "/global/reconcile")
    assert response.status_code == 200
    assert response.json()["configuration"]["version"] == 0
    assert OpenWebuiModGlobalEntity.current().revision == 0
    OpenWebuiModService.get_host.assert_not_awaited()
