from typing import Annotated

import pytest
from fastapi import APIRouter, FastAPI, File, Form, Request, UploadFile
from httpx import ASGITransport, AsyncClient

from swiss_ai_hub.api.request_limits import BodySizeLimitMiddleware

LIMIT = 100
EXEMPT = "/parsing/process"
FILE_LIMIT = 1000
LIMITED_UPLOAD = "/limited/upload"
BOUND = FILE_LIMIT + BodySizeLimitMiddleware.MULTIPART_OVERHEAD_BYTES


@pytest.fixture
def client() -> AsyncClient:
    app = FastAPI()
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=LIMIT,
        exempt_path_suffixes=(EXEMPT,),
        form_upload_limits={LIMITED_UPLOAD: FILE_LIMIT},
    )

    @app.post("/upload")
    async def upload(file: Annotated[UploadFile, File()], note: Annotated[str, Form()] = "") -> dict:
        return {"length": len(await file.read())}

    uploads = APIRouter()

    @uploads.post("/upload")
    async def included_upload(file: Annotated[UploadFile, File()]) -> dict:
        return {"length": len(await file.read())}

    @uploads.post(LIMITED_UPLOAD)
    async def limited_upload(file: Annotated[UploadFile, File()]) -> dict:
        return {"length": len(await file.read())}

    app.include_router(uploads, prefix="/api/v1/{tenant_id}/files")

    @app.post("/json")
    async def echo_json(body: dict) -> dict:
        return {"keys": len(body)}

    @app.post("/raw")
    async def echo_raw(request: Request) -> dict:
        return {"length": len(await request.body())}

    @app.put(EXEMPT)
    async def streamed(request: Request) -> dict:
        return {"length": len(await request.body())}

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_accepts_a_body_within_the_limit(client: AsyncClient):
    assert (await client.post("/json", json={"a": "b"})).status_code == 200


@pytest.mark.asyncio
async def test_rejects_a_declared_length_over_the_limit(client: AsyncClient):
    response = await client.post("/json", json={"a": "x" * LIMIT})
    assert response.status_code == 413
    assert str(LIMIT) in response.json()["detail"]


@pytest.mark.asyncio
async def test_rejects_a_chunked_body_over_the_limit(client: AsyncClient):
    async def chunks():
        yield b'{"a": "'
        yield b"x" * LIMIT
        yield b'"}'

    response = await client.post("/json", content=chunks(), headers={"Content-Type": "application/json"})
    assert response.status_code == 413


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/plain"}, {"Content-Type": "application/octet-stream"}])
async def test_a_body_of_any_other_type_or_none_is_bounded_too(client: AsyncClient, headers: dict):
    async def chunks():
        yield b"x" * (LIMIT * 2)

    response = await client.post("/raw", content=chunks(), headers=headers)
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_form_uploads_and_exempt_paths_bound_themselves(client: AsyncClient):
    upload = await client.post("/upload", files={"file": ("a.bin", b"x" * (LIMIT * 2))})
    streamed = await client.put(EXEMPT, content=b"x" * (LIMIT * 2), headers={"Content-Type": "application/pdf"})

    assert upload.json() == {"length": LIMIT * 2}
    assert streamed.status_code == 200
    assert streamed.json() == {"length": LIMIT * 2}


@pytest.mark.asyncio
async def test_a_form_upload_to_a_route_of_an_included_router_is_not_bounded(client: AsyncClient):
    """Controllers are mounted with `include_router`, which FastAPI keeps as a wrapper around the router's routes."""
    response = await client.post("/api/v1/active/files/upload", files={"file": ("a.bin", b"x" * (LIMIT * 2))})
    assert response.json() == {"length": LIMIT * 2}


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/json", "/raw"])
async def test_a_multipart_label_on_a_route_without_a_form_is_bounded(client: AsyncClient, path: str):
    response = await client.post(path, files={"file": ("a.bin", b"x" * (LIMIT * 2))})
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_a_form_upload_declaring_more_than_its_path_takes_is_refused_before_a_byte_is_read(client: AsyncClient):
    consumed = False

    async def body():
        nonlocal consumed
        consumed = True
        yield b"x" * (BOUND + 1)

    response = await client.post(
        f"/api/v1/active/files{LIMITED_UPLOAD}",
        content=body(),
        headers={"Content-Length": str(BOUND + 1), "Content-Type": "multipart/form-data; boundary=x"},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "The file is too large."
    assert consumed is False


@pytest.mark.asyncio
async def test_a_file_at_its_path_s_limit_passes_despite_the_multipart_overhead(client: AsyncClient):
    """A long name of multi-byte characters makes the part headers as large as a real upload's can get."""
    name = "é" * 120 + ".bin"

    response = await client.post(f"/api/v1/active/files{LIMITED_UPLOAD}", files={"file": (name, b"x" * FILE_LIMIT)})

    assert response.status_code == 200
    assert response.json() == {"length": FILE_LIMIT}


@pytest.mark.asyncio
async def test_a_chunked_form_upload_past_its_path_s_limit_is_refused_while_it_arrives(client: AsyncClient):
    async def body():
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n\r\n'
        yield b"x" * BOUND
        yield b"\r\n--x--\r\n"

    response = await client.post(
        f"/api/v1/active/files{LIMITED_UPLOAD}",
        content=body(),
        headers={"Content-Type": "multipart/form-data; boundary=x"},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "The file is too large."


@pytest.mark.asyncio
async def test_a_body_that_is_not_a_form_upload_keeps_the_general_bound_on_a_limited_path(client: AsyncClient):
    response = await client.post(
        f"/api/v1/active/files{LIMITED_UPLOAD}",
        content=b"file=" + b"x" * (LIMIT * 2),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 413
    assert str(LIMIT) in response.json()["detail"]
