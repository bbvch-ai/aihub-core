import re
import uuid
from collections.abc import AsyncIterator
from http import HTTPStatus
from typing import Annotated, Any

import httpx

from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_error import OpenTerminalError
from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_settings import OpenTerminalSettings
from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_disk_space import SandboxDiskSpace

_DISK_SPACE_COMMAND = "/usr/bin/df --block-size=1 --output=size,avail ~"
_DISK_SPACE_WAIT_SECONDS = 10


class OpenTerminalClient:
    """One user's view of the open-terminal sandbox, the same home that user's OpenWebUI chats work in.

    The sandbox keys homes by the `X-User-Id` it is sent and falls back to a shared account without one, so a client
    always carries the user's OpenWebUI id. Relative paths resolve against that home.
    """

    def __init__(
        self,
        openwebui_user_id: Annotated[str, "The user's OpenWebUI id, which picks their sandbox home."],
        settings: OpenTerminalSettings | None = None,
    ) -> None:
        self._settings = settings or OpenTerminalSettings()
        self.openwebui_user_id = openwebui_user_id
        self._headers = {
            "Authorization": f"Bearer {self._settings.API_KEY.get_secret_value()}",
            "X-User-Id": openwebui_user_id,
        }

    async def execute(
        self, command: str, cwd: str | None = None, wait: float | None = None, tail: int | None = None
    ) -> dict[str, Any]:
        params = {"wait": wait, "tail": tail}
        return await self._json("POST", "/execute", params=params, json={"command": command, "cwd": cwd}, wait=wait)

    async def process_status(
        self, process_id: str, wait: float | None = None, offset: int | None = None, tail: int | None = None
    ) -> dict[str, Any]:
        params = {"wait": wait, "offset": offset, "tail": tail}
        return await self._json("GET", f"/execute/{process_id}/status", params=params, wait=wait)

    async def send_input(self, process_id: str, text: str) -> dict[str, Any]:
        return await self._json("POST", f"/execute/{process_id}/input", json={"input": text})

    async def kill(self, process_id: str, force: bool = False) -> dict[str, Any]:
        return await self._json("DELETE", f"/execute/{process_id}", params={"force": force})

    async def list_processes(self) -> list[dict[str, Any]]:
        return await self._json("GET", "/execute")

    async def disk_space(self) -> SandboxDiskSpace:
        """Asked with a command, since the sandbox has no endpoint for it. It keeps a command's output on the same
        volume before answering, so a full one answers without any."""
        result = await self.execute(_DISK_SPACE_COMMAND, wait=_DISK_SPACE_WAIT_SECONDS)
        output = "".join(entry["data"] for entry in result["output"])
        figures = re.search(r"^\s*(\d+)\s+(\d+)\s*$", output, re.MULTILINE)
        if figures is None:
            raise OpenTerminalError("The code sandbox did not say how much space is free, as happens when it is full.")
        return SandboxDiskSpace(total=int(figures[1]), free=int(figures[2]))

    async def list_files(self, directory: str) -> dict[str, Any]:
        return await self._json("GET", "/files/list", params={"directory": directory})

    async def read_file(self, path: str, start_line: int | None = None, end_line: int | None = None) -> dict[str, Any]:
        params = {"path": path, "start_line": start_line, "end_line": end_line}
        return await self._json("GET", "/files/read", params=params)

    async def write_file(self, path: str, content: str) -> dict[str, Any]:
        return await self._json("POST", "/files/write", json={"path": path, "content": content})

    async def replace_file_content(self, path: str, replacements: list[dict[str, Any]]) -> dict[str, Any]:
        return await self._json("POST", "/files/replace", json={"path": path, "replacements": replacements})

    async def grep(
        self,
        query: str,
        path: str,
        regex: bool = False,
        case_insensitive: bool = False,
        include: list[str] | None = None,
        max_results: int | None = None,
    ) -> dict[str, Any]:
        params = {
            "query": query,
            "path": path,
            "regex": regex,
            "case_insensitive": case_insensitive,
            "include": include,
            "max_results": max_results,
        }
        return await self._json("GET", "/files/grep", params=params)

    async def glob(
        self, pattern: str, path: str, exclude: list[str] | None = None, max_results: int | None = None
    ) -> dict[str, Any]:
        params = {"pattern": pattern, "path": path, "exclude": exclude, "max_results": max_results}
        return await self._json("GET", "/files/glob", params=params)

    async def upload(self, directory: str, filename: str, content: bytes) -> dict[str, Any]:
        """Saves a file under this name. The form is written here because httpx sends a quote in a name as `%22`, which
        the sandbox does not undo, so the file would get another name. Control characters cannot be sent and are saved
        that way: refusing them would keep every other file of the conversation out as well."""
        boundary = uuid.uuid4().hex
        sendable = "".join(f"%{ord(character):02X}" if character < " " else character for character in filename)
        quoted = sendable.replace("\\", "\\\\").replace('"', '\\"')
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{quoted}"\r\n\r\n'.encode()
        tail = f"\r\n--{boundary}--\r\n".encode()

        async def form() -> AsyncIterator[bytes]:
            for part in (head, content, tail):
                yield part

        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(head) + len(content) + len(tail)),
        }
        return await self._json(
            "POST", "/files/upload", params={"directory": directory}, content=form(), headers=headers
        )

    async def mkdir(self, path: str) -> dict[str, Any]:
        return await self._json("POST", "/files/mkdir", json={"path": path})

    async def move(self, source: str, destination: str) -> dict[str, Any]:
        return await self._json("POST", "/files/move", json={"source": source, "destination": destination})

    async def delete(self, path: str) -> dict[str, Any]:
        """Removes a file, or a folder with everything in it."""
        return await self._json("DELETE", "/files/delete", params={"path": path})

    async def view(self, path: str) -> tuple[bytes, str]:
        """A file's raw bytes and type; unlike reading, this works for any file, binary documents included.

        Streamed and stopped at the size limit, so a huge file the code made is refused instead of filling memory."""
        try:
            async with self._http() as http, http.stream("GET", "/files/view", params={"path": path}) as response:
                if response.is_error:
                    await response.aread()
                    raise self._error(response)
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > self._settings.MAX_FILE_BYTES:
                        raise OpenTerminalError(
                            f"{path} is larger than {self._settings.MAX_FILE_BYTES} bytes, "
                            "the most a file may have here."
                        )
                return bytes(content), response.headers.get("content-type", "application/octet-stream")
        except httpx.TransportError as error:
            raise self._unreachable(error) from error

    async def _json(self, method: str, path: str, wait: float | None = None, **kwargs: Any) -> Any:
        return (await self._request(method, path, wait=wait, **kwargs)).json()

    async def _request(self, method: str, path: str, wait: float | None = None, **kwargs: Any) -> httpx.Response:
        if "params" in kwargs:
            kwargs["params"] = {key: value for key, value in kwargs["params"].items() if value is not None}
        try:
            async with self._http(wait) as http:
                response = await http.request(method, path, **kwargs)
        except httpx.TransportError as error:
            raise self._unreachable(error) from error
        if response.is_error:
            raise self._error(response)
        return response

    @staticmethod
    def _unreachable(error: httpx.TransportError) -> OpenTerminalError:
        """A sandbox that cannot be reached or does not answer in time is failing, not refusing the call."""
        return OpenTerminalError(f"The code sandbox did not respond: {error!r}", HTTPStatus.BAD_GATEWAY)

    def _http(self, wait: float | None = None) -> httpx.AsyncClient:
        timeout = self._settings.TIMEOUT + (wait or 0)
        return httpx.AsyncClient(base_url=self._settings.BASE_URL, headers=self._headers, timeout=timeout)

    @classmethod
    def _error(cls, response: httpx.Response) -> OpenTerminalError:
        return OpenTerminalError(f"{response.status_code}: {cls._reason(response)}", response.status_code)

    @staticmethod
    def _reason(response: httpx.Response) -> str:
        try:
            return str(response.json().get("detail", response.text))
        except ValueError:
            return response.text
