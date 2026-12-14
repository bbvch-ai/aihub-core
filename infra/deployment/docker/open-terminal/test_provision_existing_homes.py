"""A recreated or restored sandbox gives every existing home back to its own user, and to no one else.

Starts and recreates its own sandboxes on a fresh Docker volume, so it needs Docker and an image built from this
directory:
    docker build -t open-terminal-office:test infra/deployment/docker/open-terminal
    OPEN_TERMINAL_TEST_IMAGE=open-terminal-office:test uv run pytest infra/deployment/docker/open-terminal -v
"""

import os
import socket
import subprocess
import time
import uuid
from collections.abc import Iterator

import httpx
import pytest

IMAGE = os.environ.get("OPEN_TERMINAL_TEST_IMAGE", "")
KEY = "test-key"
STARTUP_TIMEOUT_SECONDS = 180
STARTUP_POLL_SECONDS = 2

pytestmark = pytest.mark.skipif(not IMAGE, reason="needs Docker and a built sandbox image, see the module docstring")


class Sandbox:
    """One sandbox container at a time on a volume that outlives it, the way compose recreates `open-terminal`."""

    def __init__(self, volume: str) -> None:
        self.volume = volume
        self.container = f"ot-provision-test-{uuid.uuid4().hex[:8]}"
        self.url = ""

    def start(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                self.container,
                "-v",
                f"{self.volume}:/home",
                "-e",
                "OPEN_TERMINAL_MULTI_USER=true",
                "-e",
                f"OPEN_TERMINAL_API_KEY={KEY}",
                "-p",
                f"127.0.0.1:{port}:8000",
                IMAGE,
            ],
            check=True,
            capture_output=True,
        )
        self.url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{self.url}/docs", timeout=STARTUP_POLL_SECONDS).is_success:
                    return
            except httpx.TransportError:
                pass
            time.sleep(STARTUP_POLL_SECONDS)
        logs = subprocess.run(["docker", "logs", self.container], check=False, capture_output=True, text=True)
        raise TimeoutError(f"sandbox did not start:\n{logs.stdout}{logs.stderr}")

    def stop(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.container], check=True, capture_output=True)

    def recreate(self) -> None:
        self.stop()
        self.start()

    def as_root_on_volume(self, command: str) -> None:
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                "0",
                "--entrypoint",
                "sh",
                "-v",
                f"{self.volume}:/home",
                IMAGE,
                "-c",
                command,
            ],
            check=True,
            capture_output=True,
        )

    def user(self, user_id: str) -> httpx.Client:
        return httpx.Client(
            base_url=self.url, headers={"Authorization": f"Bearer {KEY}", "X-User-Id": user_id}, timeout=30
        )


def _user_id(name: str) -> str:
    return f"{name}{uuid.uuid4().hex[:4]}-{uuid.uuid4()}"


def _run(user: httpx.Client, command: str) -> str:
    result = user.post("/execute", params={"wait": 10}, json={"command": command}).json()
    return "".join(chunk["data"] for chunk in result["output"])


def _home(user: httpx.Client) -> str:
    return user.get("/files/list").json()["dir"]


@pytest.fixture
def sandbox() -> Iterator[Sandbox]:
    volume = f"ot-provision-test-{uuid.uuid4().hex[:8]}"
    subprocess.run(["docker", "volume", "create", volume], check=True, capture_output=True)
    sandbox = Sandbox(volume)
    sandbox.start()
    yield sandbox
    sandbox.stop()
    subprocess.run(["docker", "volume", "rm", "-f", volume], check=True, capture_output=True)


def test_a_recreated_sandbox_gives_no_user_another_users_home(sandbox: Sandbox) -> None:
    first_id, second_id = _user_id("frst"), _user_id("scnd")
    assert sandbox.user(first_id).post("/files/write", json={"path": "secret.txt", "content": "private"}).is_success
    assert sandbox.user(second_id).post("/files/write", json={"path": "mine.txt", "content": "second"}).is_success
    first_home = _home(sandbox.user(first_id))

    sandbox.recreate()
    second = sandbox.user(second_id)

    assert "private" not in _run(second, f"cat {first_home}/secret.txt 2>&1; ls {first_home} 2>&1")
    assert second.get("/files/view", params={"path": "mine.txt"}).content == b"second"
    assert sandbox.user(first_id).get("/files/view", params={"path": "secret.txt"}).content == b"private"


def test_a_home_restored_as_root_belongs_to_its_user_again(sandbox: Sandbox) -> None:
    owner_id = _user_id("ownr")
    owner = sandbox.user(owner_id)
    assert owner.post("/files/write", json={"path": "docs/report.txt", "content": "private"}).is_success
    home = _home(owner)
    name = home.rsplit("/", 1)[1]

    sandbox.stop()
    sandbox.as_root_on_volume(f"chown root:root {home} {home}/docs && chmod 755 {home} {home}/docs")
    sandbox.start()
    other = sandbox.user(_user_id("othr"))

    assert "private" not in _run(other, f"cat {home}/docs/report.txt 2>&1")
    assert _run(other, f"stat -c '%U %a' {home}").strip() == f"{name} 2770"
    owner = sandbox.user(owner_id)
    assert owner.get("/files/view", params={"path": "docs/report.txt"}).content == b"private"
    assert owner.post("/files/write", json={"path": "docs/new.txt", "content": "new"}).is_success
    assert _run(owner, "cat docs/new.txt").strip() == "new"


def test_two_homes_claiming_one_uid_end_up_with_one_owner_each(sandbox: Sandbox) -> None:
    first_id, second_id = _user_id("frst"), _user_id("scnd")
    first, second = sandbox.user(first_id), sandbox.user(second_id)
    assert first.post("/files/write", json={"path": "docs/a.txt", "content": "first-private"}).is_success
    assert second.post("/files/write", json={"path": "docs/b.txt", "content": "second-private"}).is_success
    first_home, second_home = _home(first), _home(second)

    sandbox.stop()
    sandbox.as_root_on_volume(f'chown -R "$(stat -c %u:%g {first_home})" {second_home}')
    sandbox.start()
    first, second = sandbox.user(first_id), sandbox.user(second_id)

    assert "second-private" not in _run(first, f"cat {second_home}/docs/b.txt 2>&1")
    assert "first-private" not in _run(second, f"cat {first_home}/docs/a.txt 2>&1")
    assert first.get("/files/view", params={"path": "docs/a.txt"}).content == b"first-private"
    assert second.get("/files/view", params={"path": "docs/b.txt"}).content == b"second-private"
    first_home_uid, first_home_mode = _run(first, f"stat -c '%u %a' {first_home}").split()
    second_home_uid, second_home_mode = _run(second, f"stat -c '%u %a' {second_home}").split()
    second_file_uid = _run(second, "stat -c %u docs/b.txt").strip()
    assert first_home_uid != second_home_uid
    assert second_file_uid == second_home_uid
    assert first_home_mode == second_home_mode == "2770"
