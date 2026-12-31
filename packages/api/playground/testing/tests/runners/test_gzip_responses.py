from collections.abc import AsyncIterator

import pytest
from fastapi import Response
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient

from swiss_ai_hub.api.runners.api_test_runner import ApiTestRunner

LISTING = [{"agent_id": f"profile-{index}", "schema": {"type": "object", "title": "x" * 200}} for index in range(200)]


@pytest.fixture
def client() -> AsyncClient:
    app = ApiTestRunner()._get_api_app()

    @app.get("/listing")
    async def listing() -> list[dict]:
        return LISTING

    @app.get("/small")
    async def small() -> dict:
        return {"ok": True}

    @app.get("/download")
    async def download() -> Response:
        return Response(content=b"x" * 10_000, media_type="application/octet-stream")

    @app.get("/events")
    async def events() -> StreamingResponse:
        async def chunks() -> AsyncIterator[bytes]:
            for index in range(3):
                yield f"data: {'x' * 1000}{index}\n\n".encode()

        return StreamingResponse(chunks(), media_type="text/event-stream")

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_a_large_json_response_is_gzipped_for_a_client_that_accepts_it(client: AsyncClient):
    response = await client.get("/listing", headers={"Accept-Encoding": "gzip"})

    assert response.headers["content-encoding"] == "gzip"
    assert int(response.headers["content-length"]) < len(response.content) / 5
    assert response.json() == LISTING


@pytest.mark.asyncio
async def test_a_client_that_does_not_accept_gzip_gets_the_plain_body(client: AsyncClient):
    response = await client.get("/listing", headers={"Accept-Encoding": "identity"})

    assert "content-encoding" not in response.headers
    assert response.json() == LISTING


@pytest.mark.asyncio
async def test_a_small_response_is_not_compressed(client: AsyncClient):
    response = await client.get("/small", headers={"Accept-Encoding": "gzip"})

    assert "content-encoding" not in response.headers


@pytest.mark.asyncio
async def test_a_file_download_is_not_compressed(client: AsyncClient):
    """Downloads are octet-stream whatever they hold, mostly files that are compressed already."""
    response = await client.get("/download", headers={"Accept-Encoding": "gzip"})

    assert "content-encoding" not in response.headers
    assert response.headers["content-length"] == "10000"


@pytest.mark.asyncio
async def test_a_server_sent_event_stream_is_never_compressed(client: AsyncClient):
    """The OpenAI-compatible and agent streaming routes answer with SSE, which OpenWebUI reads event by event."""
    response = await client.get("/events", headers={"Accept-Encoding": "gzip"})

    assert "content-encoding" not in response.headers
    assert response.text.count("data: ") == 3
