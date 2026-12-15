from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiModHost
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModGlobalEntity

from tests.openwebui_mods.helpers import BASE, install_live_global_mod, install_mod
from tests.openwebui_mods.mod_test_redis import ModTestRedis
from tests.openwebui_mods.test_mod_global import save


def test_simultaneous_initial_reads_create_one_empty_record(client: TestClient) -> None:
    start = Barrier(8)

    def read() -> OpenWebuiModGlobalEntity:
        start.wait(timeout=10)
        return OpenWebuiModGlobalEntity.current()

    with ThreadPoolExecutor(max_workers=8) as threads:
        results = list(threads.map(lambda _: read(), range(8)))
    assert OpenWebuiModGlobalEntity.objects.count() == 1
    assert all(state.revision == state.startup_epoch == 0 for state in results)
    assert all(state.desired_json == state.committed_json for state in results)


@pytest.mark.parametrize("startup", [False, True])
def test_concurrent_saves_have_one_winner_without_lost_settings(
    client: TestClient,
    archive: bytes,
    publication: bytes,
    host: OpenWebuiModHost,
    redis: ModTestRedis,
    monkeypatch: pytest.MonkeyPatch,
    startup: bool,
) -> None:
    if startup:
        install_mod(client, archive, publication, backend_restart_required=True)
    else:
        install_live_global_mod(client, archive, publication, host)
    barrier = Barrier(2)
    replace = OpenWebuiModGlobalEntity.replace

    def coordinated_replace(previous, configuration_json, signature):
        barrier.wait(timeout=10)
        return replace(previous, configuration_json, signature)

    monkeypatch.setattr(OpenWebuiModGlobalEntity, "replace", coordinated_replace)

    def change(label: str):
        return client.put(
            BASE + "/global",
            json={"version": 0, "mods": [{"mod_id": "chat-tools", "settings": {"label": label}}]},
        )

    with ThreadPoolExecutor(max_workers=2) as threads:
        responses = list(threads.map(change, ["first", "second"]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response.json() for response in responses if response.status_code == 200)
    assert client.get(BASE + "/global").json() == winner
    assert OpenWebuiModGlobalEntity.current().revision == 1
    assert redis.messages == ([] if startup else [("openwebui:mods:changed", "changed")])


def test_concurrent_activation_is_idempotent(
    client: TestClient, archive: bytes, publication: bytes, redis: ModTestRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    save(client, [{"mod_id": "chat-tools"}])
    barrier = Barrier(2)
    activate = OpenWebuiModGlobalEntity.activate

    def coordinated_activate(previous):
        barrier.wait(timeout=10)
        return activate(previous)

    monkeypatch.setattr(OpenWebuiModGlobalEntity, "activate", coordinated_activate)
    with ThreadPoolExecutor(max_workers=2) as threads:
        responses = list(threads.map(lambda _: client.post(BASE + "/global/restart?version=1"), range(2)))
    assert [response.status_code for response in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()
    assert responses[0].json()["startup_epoch"] == 1
    assert OpenWebuiModGlobalEntity.current().revision == 2
    assert redis.messages == [("openwebui:mods:changed", "changed")] * 2
    assert client.post(BASE + "/global/restart?version=1").json()["startup_epoch"] == 1
    assert redis.messages == [("openwebui:mods:changed", "changed")] * 3
    assert OpenWebuiModGlobalEntity.current().revision == 2


def test_save_cannot_overwrite_concurrent_activation(
    client: TestClient, archive: bytes, publication: bytes, redis: ModTestRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    save(client, [{"mod_id": "chat-tools"}])
    barrier = Barrier(2)
    replace, activate = OpenWebuiModGlobalEntity.replace, OpenWebuiModGlobalEntity.activate

    def coordinated_replace(previous, configuration_json, signature):
        barrier.wait(timeout=10)
        return replace(previous, configuration_json, signature)

    def coordinated_activate(previous):
        barrier.wait(timeout=10)
        return activate(previous)

    monkeypatch.setattr(OpenWebuiModGlobalEntity, "replace", coordinated_replace)
    monkeypatch.setattr(OpenWebuiModGlobalEntity, "activate", coordinated_activate)
    with ThreadPoolExecutor(max_workers=2) as threads:
        saving = threads.submit(
            client.put,
            BASE + "/global",
            json={"version": 1, "mods": [{"mod_id": "chat-tools", "settings": {"new": True}}]},
        )
        activating = threads.submit(client.post, BASE + "/global/restart?version=1")
        saved, activated = saving.result(), activating.result()
    state = client.get(BASE + "/global").json()
    if saved.status_code == 200:
        assert activated.status_code == 409
        assert state["configuration"]["version"] == 2
        assert state["committed_version"] == state["startup_epoch"] == 0
        assert state["restart_required"] is True
    else:
        assert saved.status_code == 409
        assert activated.status_code == 202
        assert state["configuration"]["version"] == state["committed_version"] == state["startup_epoch"] == 1
        assert state["restart_required"] is False
    assert OpenWebuiModGlobalEntity.current().revision == 2
    assert redis.messages == ([] if saved.status_code == 200 else [("openwebui:mods:changed", "changed")])
