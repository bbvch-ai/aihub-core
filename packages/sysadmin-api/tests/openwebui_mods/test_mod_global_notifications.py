import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiModHost
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModGlobalEntity

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_global_service import OpenWebuiModGlobalService
from tests.openwebui_mods.helpers import BASE, install_live_global_mod, install_mod
from tests.openwebui_mods.mod_test_redis import ModTestRedis
from tests.openwebui_mods.test_mod_global import save

WAKE = ("openwebui:mods:changed", "changed")


@pytest.mark.parametrize("startup", [False, True])
def test_notification_follows_committed_snapshot_and_contains_no_configuration(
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
    persisted = []
    publish = redis.publish

    async def observe_commit(channel: str, message: str) -> int:
        stored = OpenWebuiModGlobalEntity.current()
        persisted.append((json.loads(stored.committed_json), stored.startup_epoch))
        return await publish(channel, message)

    monkeypatch.setattr(redis, "publish", observe_commit)
    selection = {"mod_id": "chat-tools", "settings": {"private": "value"}}
    save(client, [selection])
    if startup:
        assert redis.messages == persisted == []
        assert client.post(BASE + "/global/restart?version=1").status_code == 202
    assert redis.messages == [WAKE]
    assert len(persisted) == 1
    configuration, startup_epoch = persisted[0]
    assert configuration["version"] == 1
    assert configuration["mods"][0]["settings"] == selection["settings"]
    assert startup_epoch == int(startup)


def test_pending_save_and_unchanged_reconcile_do_not_notify(
    client: TestClient,
    archive: bytes,
    publication: bytes,
    redis: ModTestRedis,
) -> None:
    install_mod(client, archive, publication, backend_restart_required=True)
    state = save(client, [{"mod_id": "chat-tools"}])
    assert state["restart_required"] is True
    assert client.post(BASE + "/global/reconcile").status_code == 200
    assert client.put(BASE + "/global", json={"version": 0, "mods": []}).status_code == 409
    assert client.post(BASE + "/global/restart?version=0").status_code == 409
    assert redis.messages == []
    assert OpenWebuiModGlobalEntity.current().revision == 1


@pytest.mark.parametrize("startup", [False, True])
@pytest.mark.parametrize("timeout", [False, True])
def test_publish_failure_preserves_success_and_retry_can_notify(
    client: TestClient,
    archive: bytes,
    publication: bytes,
    host: OpenWebuiModHost,
    redis: ModTestRedis,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    startup: bool,
    timeout: bool,
) -> None:
    if startup:
        install_mod(client, archive, publication, backend_restart_required=True)
        save(client, [{"mod_id": "chat-tools"}])
    else:
        install_live_global_mod(client, archive, publication, host)
    publish = redis.publish
    cancelled = []

    async def unavailable(channel: str, message: str) -> int:
        if not timeout:
            raise RedisConnectionError("fixture outage")
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)
        return 0

    failing_publish = AsyncMock(side_effect=unavailable)
    monkeypatch.setattr(redis, "publish", failing_publish)
    monkeypatch.setattr(OpenWebuiModGlobalService, "NOTIFY_TIMEOUT_SECONDS", 0.01)
    response = (
        client.post(BASE + "/global/restart?version=1")
        if startup
        else client.put(BASE + "/global", json={"version": 0, "mods": [{"mod_id": "chat-tools"}]})
    )
    assert response.status_code == (202 if startup else 200), response.text
    committed = OpenWebuiModGlobalEntity.current()
    assert json.loads(committed.committed_json)["version"] == 1
    assert committed.startup_epoch == int(startup)
    failing_publish.assert_awaited_once_with(*WAKE)
    assert cancelled == ([True] if timeout else [])
    assert "Could not notify Open WebUI workers of committed mods" in caplog.text

    monkeypatch.setattr(redis, "publish", publish)
    retry = client.post(BASE + "/global/restart?version=1")
    assert retry.status_code == 202
    assert retry.json()["startup_epoch"] == committed.startup_epoch
    assert OpenWebuiModGlobalEntity.current().revision == committed.revision
    assert redis.messages == [WAKE]
