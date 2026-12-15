import time
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModEntity, OpenWebuiModGlobalEntity

from tests.openwebui_mods.helpers import BASE, ModTestAuth, install_mod
from tests.openwebui_mods.mod_test_redis import ModTestRedis

INTERNAL = "/api/v1/internal/openwebui-mods"


def heartbeat(instance_id: str = "pod-one", **changes) -> dict:
    return {
        "instance_id": instance_id,
        "pid": 42,
        "version": 1,
        "startup_epoch": 1,
        "ready": True,
        "error": None,
        **changes,
    }


@pytest.mark.parametrize("authorization", [None, "", "Bearer", "Bearer wrong", "Basic mod-test-service-token"])
@pytest.mark.parametrize("endpoint", ["global", "archive", "worker"])
def test_internal_routes_require_service_token_before_any_storage_access(
    client: TestClient,
    internal_headers: dict[str, str],
    storage: MagicMock,
    redis: ModTestRedis,
    authorization: str | None,
    endpoint: str,
) -> None:
    headers = {} if authorization is None else {"Authorization": authorization}
    if endpoint == "global":
        response = client.get(INTERNAL + "/global", headers=headers)
    elif endpoint == "archive":
        response = client.get(INTERNAL + "/archives/sources/" + "a" * 64, headers=headers)
    else:
        response = client.put(INTERNAL + f"/workers/{uuid4()}", json=heartbeat(), headers=headers)
    assert response.status_code == 401
    assert OpenWebuiModGlobalEntity.objects.count() == 0
    assert storage.mock_calls == []
    assert redis.records == {}


def test_internal_service_auth_is_independent_of_user_role(
    client: TestClient, internal_headers: dict[str, str], auth: ModTestAuth
) -> None:
    auth.is_admin = auth.authenticated = False
    response = client.get(INTERNAL + "/global", headers=internal_headers)
    assert response.status_code == 200
    assert response.json() == {"configuration": {"version": 0, "mods": []}, "startup_epoch": 0}


def test_empty_service_token_never_authenticates(
    client: TestClient, internal_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENWEBUI_SCIM_TOKEN", "")
    response = client.get(INTERNAL + "/global", headers={"Authorization": "Bearer "})
    assert response.status_code == 401


def test_internal_routes_are_excluded_from_public_openapi(client: TestClient) -> None:
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    assert not any("/internal/" in path for path in paths)
    schema = client.get("/api/v1/openapi.json").json()["components"]["schemas"]["OpenWebuiModCommitResult"]
    assert {"version", "startup_epoch"} <= schema["properties"].keys()


def test_old_archives_remain_readable_after_catalog_replacement(
    client: TestClient,
    internal_headers: dict[str, str],
    archive: bytes,
    publication: bytes,
    storage: MagicMock,
) -> None:
    old_publication = install_mod(client, archive, publication, backend_restart_required=True)
    old_source = OpenWebuiModEntity.find_mod("chat-tools").source_revision
    install_mod(client, archive, publication, version="2", backend_restart_required=True)
    for kind, revision in [("sources", old_source), ("publications", old_publication)]:
        response = client.get(f"{INTERNAL}/archives/{kind}/{revision}", headers=internal_headers)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/zip"
        assert response.content == storage.objects[f"{kind}/{revision}.zip"]
        assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("kind,revision", [("other", "a" * 64), ("sources", "a" * 63), ("sources", "A" * 64)])
def test_internal_archive_paths_are_strict(
    client: TestClient, internal_headers: dict[str, str], storage: MagicMock, kind: str, revision: str
) -> None:
    assert client.get(f"{INTERNAL}/archives/{kind}/{revision}", headers=internal_headers).status_code == 422
    storage.get_object.assert_not_called()


def test_missing_internal_archive_is_reported_as_missing(client: TestClient, internal_headers: dict[str, str]) -> None:
    response = client.get(INTERNAL + "/archives/publications/" + "a" * 64, headers=internal_headers)
    assert response.status_code == 404


def test_worker_heartbeats_are_distinct_across_pods_and_expire(
    client: TestClient, internal_headers: dict[str, str], redis: ModTestRedis
) -> None:
    workers = [uuid4(), uuid4()]
    before = time.time()
    for worker, instance in zip(workers, ("pod-one", "pod-two"), strict=True):
        response = client.put(INTERNAL + f"/workers/{worker}", headers=internal_headers, json=heartbeat(instance))
        assert response.status_code == 204
    state = client.get(BASE + "/global").json()
    assert {worker["worker_id"] for worker in state["workers"]} == {str(worker) for worker in workers}
    assert [worker["pid"] for worker in state["workers"]] == [42, 42]
    assert all(before <= worker["updated_at"] <= time.time() for worker in state["workers"])
    assert "expected_workers" not in state and "boot_id" not in state
    redis.now += 10
    response = client.put(
        INTERNAL + f"/workers/{workers[0]}",
        headers=internal_headers,
        json=heartbeat(ready=False, error="Startup mod failed"),
    )
    assert response.status_code == 204
    redis.now += 6
    remaining = client.get(BASE + "/global").json()["workers"]
    assert len(remaining) == 1
    assert remaining[0]["worker_id"] == str(workers[0])
    assert remaining[0]["ready"] is False
    assert remaining[0]["error"] == "Startup mod failed"
    redis.now += 10
    assert client.get(BASE + "/global").json()["workers"] == []


@pytest.mark.parametrize(
    "changes", [{"pid": 0}, {"startup_epoch": -1}, {"version": -1}, {"ready": "yes"}, {"updated_at": 1.0}]
)
def test_worker_heartbeat_rejects_invalid_fields_and_client_timestamps(
    client: TestClient, internal_headers: dict[str, str], redis: ModTestRedis, changes: dict
) -> None:
    response = client.put(INTERNAL + f"/workers/{uuid4()}", headers=internal_headers, json=heartbeat(**changes))
    assert response.status_code == 422
    assert redis.records == {}


def test_worker_identity_must_be_a_uuid(client: TestClient, internal_headers: dict[str, str]) -> None:
    response = client.put(INTERNAL + "/workers/pod-one:42", headers=internal_headers, json=heartbeat())
    assert response.status_code == 422
