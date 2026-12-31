"""How the open-terminal client talks to the sandbox: always as one user, never as the shared fallback account."""

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from swiss_ai_hub.core.infrastructure.open_terminal import open_terminal_client
from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_client import OpenTerminalClient
from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_error import OpenTerminalError
from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_settings import OpenTerminalSettings

pytestmark = pytest.mark.unit


class _Sandbox:
    """Answers like the sandbox and records what it was sent."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.timeouts: list[Any] = []
        self.command_output: list[dict[str, str]] = []


@pytest.fixture
def sandbox(monkeypatch: pytest.MonkeyPatch) -> _Sandbox:
    recorded = _Sandbox()

    def respond(request: httpx.Request) -> httpx.Response:
        recorded.requests.append(request)
        if "unreachable" in str(request.url):
            raise httpx.ConnectError("Connection refused", request=request)
        if request.url.path == "/files/view":
            return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
        if request.url.params.get("path") == "missing.txt":
            return httpx.Response(404, json={"detail": "File not found"})
        return httpx.Response(200, json={"ok": True, "output": recorded.command_output})

    real_client = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        recorded.timeouts.append(kwargs["timeout"])
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(open_terminal_client.httpx, "AsyncClient", client)
    return recorded


def _client() -> OpenTerminalClient:
    settings = OpenTerminalSettings(BASE_URL="http://sandbox:8000", API_KEY=SecretStr("key"), TIMEOUT=30)
    return OpenTerminalClient("owui-user-1", settings)


@pytest.mark.asyncio
async def test_every_request_names_the_user_and_carries_the_key(sandbox: _Sandbox) -> None:
    await _client().list_files("conversations/t1")

    assert sandbox.requests[0].headers["x-user-id"] == "owui-user-1"
    assert sandbox.requests[0].headers["authorization"] == "Bearer key"


@pytest.mark.asyncio
async def test_unset_options_are_left_to_the_sandbox(sandbox: _Sandbox) -> None:
    await _client().read_file("notes.txt")

    assert dict(sandbox.requests[0].url.params) == {"path": "notes.txt"}


@pytest.mark.asyncio
async def test_a_command_may_take_its_wait_on_top_of_the_timeout(sandbox: _Sandbox) -> None:
    await _client().execute("python3 run.py", cwd="conversations/t1", wait=60)

    assert sandbox.requests[0].url.params["wait"] == "60"
    assert sandbox.timeouts == [90]


@pytest.mark.asyncio
async def test_the_free_space_is_that_of_the_volume_with_the_homes(sandbox: _Sandbox) -> None:
    sandbox.command_output = [
        {"type": "output", "data": "    1B-blocks      Avail\r\n"},
        {"type": "output", "data": " 2147483648  536870912\r\n"},
    ]

    space = await _client().disk_space()

    assert (space.total, space.free) == (2_147_483_648, 536_870_912)


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["", "df: /home/u: No such file or directory", "1B-blocks Avail\r\n- -\r\n"])
async def test_a_sandbox_that_cannot_say_how_full_it_is_refuses(sandbox: _Sandbox, output: str) -> None:
    sandbox.command_output = [{"type": "output", "data": output}] if output else []
    client = _client()

    with pytest.raises(OpenTerminalError, match="as happens when it is full") as refused:
        await client.disk_space()

    assert refused.value.status_code == 400


@pytest.mark.asyncio
async def test_a_refusal_carries_the_sandbox_reason(sandbox: _Sandbox) -> None:
    client = _client()

    with pytest.raises(OpenTerminalError, match="404: File not found"):
        await client.read_file("missing.txt")


@pytest.mark.asyncio
async def test_a_refusal_carries_the_sandbox_status(sandbox: _Sandbox) -> None:
    client = _client()

    with pytest.raises(OpenTerminalError) as refused:
        await client.read_file("missing.txt")

    assert refused.value.status_code == 404


@pytest.mark.asyncio
async def test_a_file_over_the_size_limit_is_refused(sandbox: _Sandbox) -> None:
    settings = OpenTerminalSettings(BASE_URL="http://sandbox:8000", API_KEY=SecretStr("key"), MAX_FILE_BYTES=3)
    client = OpenTerminalClient("owui-user-1", settings)

    with pytest.raises(OpenTerminalError, match="larger than 3 bytes"):
        await client.view("report.pdf")


@pytest.mark.asyncio
async def test_viewing_returns_the_raw_bytes_of_any_file(sandbox: _Sandbox) -> None:
    assert await _client().view("report.pdf") == (b"%PDF", "application/pdf")


@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["list_files", "view"])
async def test_an_unreachable_sandbox_is_a_failure_not_a_refusal(sandbox: _Sandbox, call: str) -> None:
    operation = getattr(_client(), call)

    with pytest.raises(OpenTerminalError) as failed:
        await operation("unreachable")

    assert failed.value.status_code == 502


@pytest.mark.asyncio
async def test_an_uploaded_file_keeps_the_quotes_in_its_name(sandbox: _Sandbox) -> None:
    await _client().upload("conversations/t1", 'Büro "final" a\\b.csv', b"1;2\r\n")

    request = sandbox.requests[0]
    boundary = request.headers["content-type"].split("boundary=")[1]
    assert request.url.params["directory"] == "conversations/t1"
    assert int(request.headers["content-length"]) == len(request.content)
    assert request.content.decode() == (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="Büro \\"final\\" a\\\\b.csv"\r\n\r\n'
        f"1;2\r\n\r\n--{boundary}--\r\n"
    )


@pytest.mark.asyncio
async def test_a_name_cannot_break_out_of_the_upload_form(sandbox: _Sandbox) -> None:
    await _client().upload("conversations/t1", "a\r\nX: y\t.csv", b"")

    assert b'filename="a%0D%0AX: y%09.csv"\r\n\r\n' in sandbox.requests[0].content
