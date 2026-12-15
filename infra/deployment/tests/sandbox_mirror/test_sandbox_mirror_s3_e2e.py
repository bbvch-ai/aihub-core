"""End-to-end test of the sandbox mirror script (sandbox-mirror.sh) against a real SeaweedFS S3 gateway: S3 metadata,
server-side moves into .deleted/, and that the narrow sandbox-mirror identity is enough for all of them.

NOT part of CI: it starts its own compose project `sandbox-mirror-e2e` (SeaweedFS from compose-config.yml) and removes
it with its volume afterwards. It touches no dev-stack data and needs no dev container.

    uv run pytest infra/deployment/tests/sandbox_mirror/test_sandbox_mirror_s3_e2e.py -v

The local-to-local behaviour (excludes, names, bad values, failures) is covered by test_sandbox_mirror_script.py.
"""

import json
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Self

import pytest
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
DEPLOYMENT_DIR = HERE.parents[1]
PROJECT = "sandbox-mirror-e2e"
NETWORK = f"{PROJECT}_default"
SCRIPT_IN_CONTAINER = "/usr/local/bin/sandbox-mirror.sh"
MIB = 1024 * 1024
TIMEOUT_SECONDS = 120
ADMIN = ("e2e-admin", "e2e-admin-secret")
MIRROR = ("e2e-sandbox-mirror", "e2e-sandbox-mirror-secret")
# The command sandbox-mirror ran before #2040, with compose's `$$` unescaped.
PRE_CAP_COMMAND = (
    "rclone sync /home mirror:sandbox-files"
    " --metadata --skip-links --max-size 200M"
    ' --exclude "/.deleted/**" --exclude "/user/**"'
    ' --exclude ".cache/**" --exclude ".local/**" --exclude ".npm/**"'
    ' --exclude "**/.venv/**" --exclude "**/node_modules/**" --exclude "**/__pycache__/**"'
    ' --backup-dir "mirror:sandbox-files/.deleted/$(date +%Y-%m-%dT%H%M%S)"'
    " --log-level NOTICE"
)
# rclone lists a newline in a name as this symbol.
LISTED_NEWLINE = "\u240a"
# Newest first; the 0-byte name with a newline is the oldest.
BOB_FILES = [("#n1", MIB), ("n2", 5 * MIB // 2), ("n3 |x", MIB), (" n4", MIB), ("n5", MIB // 2), ("new\nline", 0)]


class S3Object(BaseModel):
    """What the mirror stored for one file. atime moves with every read of the source, and on S3 btime is when the
    object was written, so both are left out."""

    size: int
    mod_time: str
    metadata: dict[str, str]

    @classmethod
    def from_lsjson(cls, entry: dict) -> Self:
        metadata = {key: value for key, value in entry.get("Metadata", {}).items() if key not in {"atime", "btime"}}
        return cls(size=entry["Size"], mod_time=entry["ModTime"], metadata=metadata)


class Scenario(BaseModel):
    baseline: dict[str, S3Object]
    first: dict[str, S3Object]
    first_logs: str
    second: dict[str, S3Object]
    second_logs: str


def _images() -> tuple[str, str]:
    config = yaml.safe_load((DEPLOYMENT_DIR / "compose-config.yml").read_text(encoding="utf-8"))
    prefix, tags = config["global"]["registry_prefix"], config["image_tags"]
    return prefix + tags["rclone"], prefix + tags["seaweedfs"]


RCLONE_IMAGE, SEAWEEDFS_IMAGE = _images()


def _remote_env(remote: str, keys: tuple[str, str]) -> list[str]:
    """The mirror's remote is set up as compose sets it; only the admin's may create the bucket."""
    prefix = f"RCLONE_CONFIG_{remote.upper()}_"
    settings = {
        "TYPE": "s3",
        "PROVIDER": "SeaweedFS",
        "ENDPOINT": "http://seaweedfs:8333",
        "ACCESS_KEY_ID": keys[0],
        "SECRET_ACCESS_KEY": keys[1],
        "NO_CHECK_BUCKET": str(remote == "mirror").lower(),
    }
    return [arg for key, value in settings.items() for arg in ("-e", f"{prefix}{key}={value}")]


def _compose(*args: str) -> None:
    subprocess.run(
        ["docker", "compose", "-p", PROJECT, "-f", str(HERE / "docker-compose.yml"), *args],
        check=True,
        capture_output=True,
        env={**os.environ, "SEAWEEDFS_IMAGE": SEAWEEDFS_IMAGE},
    )


def admin_rclone(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            *("docker", "run", "--rm", "--network", NETWORK, *_remote_env("admin", ADMIN)),
            *("-e", "RCLONE_CONFIG=/dev/null", "--entrypoint", "rclone", RCLONE_IMAGE, *args),
        ],
        check=check,
        capture_output=True,
        text=True,
    )


def _wait_for_s3() -> None:
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while admin_rclone("mkdir", "admin:sandbox-files", check=False).returncode != 0:
        if time.monotonic() > deadline:
            raise TimeoutError("SeaweedFS S3 did not come up")
        time.sleep(2)


def bucket() -> dict[str, S3Object]:
    listing = admin_rclone("lsjson", "-R", "-M", "--files-only", "admin:sandbox-files").stdout
    return {entry["Path"]: S3Object.from_lsjson(entry) for entry in json.loads(listing)}


def _render_script(directory: Path) -> Path:
    environment = Environment(
        loader=FileSystemLoader(DEPLOYMENT_DIR), keep_trailing_newline=True, autoescape=select_autoescape()
    )
    script = directory / "sandbox-mirror.sh"
    script.write_text(environment.get_template("templates/configs/sandbox-mirror.sh.j2").render(), encoding="utf-8")
    return script


def _logs(name: str) -> str:
    result = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=True)
    return result.stdout + result.stderr


def run_mirror(homes: Path, script: Path, cap: str) -> str:
    """Starts the mirror as compose does, waits for its first run and stops it before the next one."""
    name = f"sandbox-mirror-e2e-{uuid.uuid4().hex[:12]}"
    subprocess.run(
        [
            *("docker", "run", "-d", "--name", name, "--network", NETWORK, *_remote_env("mirror", MIRROR)),
            *("-v", f"{homes}:/home:ro", "-v", f"{script}:{SCRIPT_IN_CONTAINER}:ro"),
            *("-e", "SANDBOX_MIRROR_INTERVAL_SECONDS=3600", "-e", f"SANDBOX_MIRROR_MAX_HOME_MB={cap}"),
            *("--entrypoint", "/bin/sh", RCLONE_IMAGE, SCRIPT_IN_CONTAINER),
        ],
        check=True,
        capture_output=True,
    )
    try:
        deadline = time.monotonic() + TIMEOUT_SECONDS
        while "run finished" not in (logs := _logs(name)):
            if time.monotonic() > deadline:
                raise TimeoutError(f"no finished run within {TIMEOUT_SECONDS} s:\n{logs}")
            time.sleep(0.5)
        # Docker copies stdout and stderr separately; once the container has exited, both are complete.
        subprocess.run(["docker", "kill", name], capture_output=True, check=True)
        subprocess.run(["docker", "wait", name], capture_output=True, check=True)
        logs = _logs(name)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=True)
    return logs


def run_pre_cap_command(homes: Path) -> None:
    subprocess.run(
        [
            *("docker", "run", "--rm", "--network", NETWORK, *_remote_env("mirror", MIRROR)),
            *("-v", f"{homes}:/home:ro", "--entrypoint", "/bin/sh", RCLONE_IMAGE, "-c", PRE_CAP_COMMAND),
        ],
        check=True,
        capture_output=True,
    )


def _write(path: Path, size: int = 16, mtime: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(size))
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def _seed_homes(homes: Path) -> None:
    for name in ("a.txt", "proj/main.py", "#hash.txt", " leading.txt", "pipe|name.txt", "node_modules/x.js"):
        _write(homes / "alice" / name)
    now = time.time()
    for age, (name, size) in enumerate(BOB_FILES, start=1):
        _write(homes / "bob" / name, size, mtime=now - 60 * age)
    _write(homes / "bob/node_modules/huge", 5 * MIB)
    _write(homes / "carol/notes.txt")
    _write(homes / "carol/sub/deep.txt")
    _write(homes / "dave/report.md")


@pytest.fixture(scope="module")
def seaweedfs() -> Iterator[None]:
    _compose("up", "-d")
    try:
        _wait_for_s3()
        yield
    finally:
        _compose("down", "-v")


@pytest.fixture(scope="module")
def scenario(seaweedfs: None, tmp_path_factory: pytest.TempPathFactory) -> Scenario:
    """The pre-cap command's copy, then two runs of the script with a 3 MB cap around a new file and a removed home."""
    workspace = tmp_path_factory.mktemp("sandbox-mirror-e2e")
    homes, script = workspace / "homes", _render_script(workspace)
    _seed_homes(homes)
    run_pre_cap_command(homes)
    baseline = bucket()
    admin_rclone("purge", "admin:sandbox-files")
    admin_rclone("mkdir", "admin:sandbox-files")
    first_logs = run_mirror(homes, script, "3")
    first = bucket()
    _write(homes / "bob/n0", MIB, mtime=time.time())
    shutil.rmtree(homes / "carol")
    time.sleep(1)
    second_logs = run_mirror(homes, script, "3")
    return Scenario(baseline=baseline, first=first, first_logs=first_logs, second=bucket(), second_logs=second_logs)


def _live(objects: dict[str, S3Object], user: str) -> dict[str, S3Object]:
    return {path: state for path, state in objects.items() if path.startswith(f"{user}/")}


def _set_aside(objects: dict[str, S3Object], user: str) -> set[str]:
    return {path.split("/", 3)[3] for path in objects if path.startswith(".deleted/") and path.split("/", 3)[2] == user}


def test_homes_under_the_cap_are_stored_as_before(scenario: Scenario) -> None:
    """E1: the same objects with the same sizes, times and metadata as the pre-cap command stored."""
    for user in ("alice", "dave"):
        assert _live(scenario.first, user) == _live(scenario.baseline, user)
    assert _live(scenario.first, "alice")["alice/a.txt"].metadata.keys() >= {"mtime", "mode", "uid", "gid"}


def test_a_home_over_the_cap_keeps_the_newest_files_that_fit(scenario: Scenario) -> None:
    """E4"""
    assert set(_live(scenario.first, "bob")) == {"bob/#n1", "bob/n3 |x", "bob/ n4", f"bob/new{LISTED_NEWLINE}line"}
    assert "capped user=bob home_mb=6.0 cap_mb=3 copied_mb=3.0" in scenario.first_logs


def test_a_new_file_moves_the_oldest_kept_copy_aside(scenario: Scenario) -> None:
    """E7"""
    assert set(_live(scenario.second, "bob")) == {"bob/n0", "bob/#n1", "bob/n3 |x", f"bob/new{LISTED_NEWLINE}line"}
    assert " n4" in _set_aside(scenario.second, "bob")


def test_a_removed_home_moves_to_deleted(scenario: Scenario) -> None:
    """E8: only the move is asserted; SeaweedFS can still list the emptied prefix for a while."""
    assert _live(scenario.second, "carol") == {}
    assert _set_aside(scenario.second, "carol") == {"notes.txt", "sub/deep.txt"}


def test_the_sandbox_mirror_identity_is_enough_for_every_step(scenario: Scenario) -> None:
    for logs in (scenario.first_logs, scenario.second_logs):
        assert "ERROR" not in logs
        assert "Config file" not in logs
        assert "failed=0" in logs
