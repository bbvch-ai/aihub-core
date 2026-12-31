from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException, Request
from swiss_ai_hub.core.auth import OpenWebuiAuthHandler


@pytest.mark.asyncio
async def test_mod_host_refreshes_signatures_accepted_by_the_api(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    backend = Path(__file__).resolve().parents[6] / "infra/deployment/docker/open-webui/mods/backend"
    (tmp_path / "aihub_mods").symlink_to(backend, target_is_directory=True)
    monkeypatch.syspath_prepend(str(tmp_path))
    from aihub_mods.hub_client import HubClient

    secret = "test-mod-signature-secret-" * 4
    monkeypatch.setenv("AUTH_OPEN_WEBUI_SIGNING_SECRET", secret)
    verifier = OpenWebuiAuthHandler(base_auth_handler=MagicMock())
    now = 1_800_000_000
    monkeypatch.setattr("time.time", lambda: now)
    requests: list[Request] = []

    def verify(request: Request) -> None:
        verifier._reject_unless_recently_signed(
            request,
            request.headers["x-openwebui-signature"],
            request.headers["x-openwebui-user-name"],
            request.headers["x-openwebui-user-email"],
        )

    def receive(request: httpx.Request) -> httpx.Response:
        received = Request({"type": "http", "headers": [(name.lower(), value) for name, value in request.headers.raw]})
        verify(received)
        requests.append(received)
        return httpx.Response(200, json={})

    host = HubClient("http://hub", "service-token", secret, transport=httpx.MockTransport(receive))
    try:
        await host.request(
            "POST", "active", "/configuration", name="Müller", email="reader@example.test", content=b"{}"
        )
        now += verifier.SIGNATURE_MAX_AGE_SECONDS + 1
        await host.request(
            "POST", "active", "/configuration", name="Müller", email="reader@example.test", content=b"{}"
        )
    finally:
        await host.http.aclose()

    assert requests[0].headers["x-openwebui-user-name"] == "M%C3%BCller"
    assert requests[0].headers["x-openwebui-timestamp"] != requests[1].headers["x-openwebui-timestamp"]
    with pytest.raises(HTTPException) as expired:
        verify(requests[0])
    assert (expired.value.status_code, expired.value.detail) == (401, "Expired OpenWebUI signature.")
