"""Behaviour of the sandbox mirror script (sandbox-mirror.sh), run in the shipped rclone image against plain folders:
the remote is a local folder instead of the sandbox-files bucket, so Python can check every copied file's size, mtime,
mode and owner. Needs Docker and the linux/amd64 rclone image; CI runs it in its own job.

    uv run pytest infra/deployment/tests/sandbox_mirror/test_sandbox_mirror_script.py -v

S3 metadata and server-side moves on SeaweedFS are covered by the manual test_sandbox_mirror_s3_e2e.py.
"""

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

DEPLOYMENT_DIR = Path(__file__).resolve().parents[2]
TEMPLATE = "templates/configs/sandbox-mirror.sh.j2"
SCRIPT_IN_CONTAINER = "/usr/local/bin/sandbox-mirror.sh"
MIB = 1024 * 1024
RUN_TIMEOUT_SECONDS = 120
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
SHIM = """#!/bin/sh
echo "$*" >> /shim/calls
if [ -n "${SHIM_FAIL:-}" ]; then
  case "$*" in *"$SHIM_FAIL"*) exit 3 ;; esac
fi
exec /usr/local/bin/rclone "$@"
"""
ALICE_NAMES = [
    "name with space.txt",
    "#hash.txt",
    "pipe|name.txt",
    " leading.txt",
    "new\nline.txt",
    "tab\there.txt",
    "back\\slash.txt",
    "trailing.txt ",
]
ALICE_EXCLUDED_FOLDERS = [
    "node_modules/x.js",
    ".venv/lib/x",
    "proj/__pycache__/a.pyc",
    ".cache/c",
    "proj/.cache/y",
    ".local/share/z",
    ".npm/z",
]
# big.bin is over the 200 MiB limit, link points outside the home.
ALICE_EXCLUDED = [*ALICE_EXCLUDED_FOLDERS, "big.bin", "link"]
# Newest first; the 0-byte name with a newline is the oldest.
BOB_FILES = [("#n1", MIB), ("n2", 5 * MIB // 2), ("n3 |x", MIB), (" n4", MIB), ("n5", MIB // 2), ("new\nline", 0)]


class FileState(BaseModel):
    size: int
    mtime_ns: int
    mode: int
    uid: int
    gid: int

    @classmethod
    def from_path(cls, path: Path) -> Self:
        stat = path.lstat()
        return cls(size=stat.st_size, mtime_ns=stat.st_mtime_ns, mode=stat.st_mode, uid=stat.st_uid, gid=stat.st_gid)


class MirrorRun(BaseModel):
    logs: str
    files: dict[str, FileState]


class TwoRuns(BaseModel):
    first: MirrorRun
    second: MirrorRun
    baseline: dict[str, FileState]


def _image() -> str:
    config = yaml.safe_load((DEPLOYMENT_DIR / "compose-config.yml").read_text(encoding="utf-8"))
    return config["global"]["registry_prefix"] + config["image_tags"]["rclone"]


IMAGE = _image()


def _render_script(directory: Path) -> Path:
    """Renders the template as generate_compose does, so the test runs the script that ships."""
    environment = Environment(
        loader=FileSystemLoader(DEPLOYMENT_DIR), keep_trailing_newline=True, autoescape=select_autoescape()
    )
    script = directory / "sandbox-mirror.sh"
    script.write_text(environment.get_template(TEMPLATE).render(), encoding="utf-8")
    return script


def _write(path: Path, size: int = 16, mtime: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(size))
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def _snapshot(destination: Path) -> dict[str, FileState]:
    root = destination / "sandbox-files"
    return {
        path.relative_to(root).as_posix(): FileState.from_path(path)
        for path in root.rglob("*")
        if path.is_file() and not path.is_symlink()
    }


def _settings(cap: str) -> dict[str, str]:
    return {"SANDBOX_MIRROR_INTERVAL_SECONDS": "3600", "SANDBOX_MIRROR_MAX_HOME_MB": cap}


def _docker_args(
    homes: Path,
    destination: Path,
    script: Path,
    settings: dict[str, str],
    shim: Path | None = None,
    shim_fail: str = "",
) -> list[str]:
    args = [
        *("-v", f"{homes}:/home:ro", "-v", f"{destination}:/dest", "-w", "/dest"),
        *("-v", f"{script}:{SCRIPT_IN_CONTAINER}:ro", "-e", "RCLONE_CONFIG_MIRROR_TYPE=local"),
        *(arg for name, value in settings.items() for arg in ("-e", f"{name}={value}")),
    ]
    if shim is not None:
        args += ["-v", f"{shim}:/shim", "-e", "PATH=/shim:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"]
        args += ["-e", f"SHIM_FAIL={shim_fail}"]
    return [*args, "--entrypoint", "/bin/sh", IMAGE, SCRIPT_IN_CONTAINER]


def _logs(name: str) -> str:
    result = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=True)
    return result.stdout + result.stderr


def _wait_for_first_run(name: str) -> None:
    deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
    while "run finished" not in _logs(name):
        if time.monotonic() > deadline:
            raise TimeoutError(f"no finished run within {RUN_TIMEOUT_SECONDS} s:\n{_logs(name)}")
        time.sleep(0.5)


def _final_logs(name: str) -> str:
    """Docker copies stdout and stderr separately, so an error printed before the summary can still be on its way; once
    the container has exited, both streams are complete."""
    subprocess.run(["docker", "kill", name], capture_output=True, check=True)
    subprocess.run(["docker", "wait", name], capture_output=True, check=True)
    return _logs(name)


def run_mirror(
    homes: Path, destination: Path, script: Path, cap: str, shim: Path | None = None, shim_fail: str = ""
) -> MirrorRun:
    """Starts the mirror, waits for its first run to finish and stops it before the next one."""
    name = f"sandbox-mirror-test-{uuid.uuid4().hex[:12]}"
    args = _docker_args(homes, destination, script, _settings(cap), shim, shim_fail)
    subprocess.run(["docker", "run", "-d", "--name", name, *args], capture_output=True, check=True)
    try:
        _wait_for_first_run(name)
        logs = _final_logs(name)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=True)
    assert "Config file" not in logs
    return MirrorRun(logs=logs, files=_snapshot(destination))


def run_pre_cap_command(homes: Path, destination: Path) -> dict[str, FileState]:
    subprocess.run(
        [
            *("docker", "run", "--rm", "-v", f"{homes}:/home:ro", "-v", f"{destination}:/dest", "-w", "/dest"),
            *("-e", "RCLONE_CONFIG_MIRROR_TYPE=local", "--entrypoint", "/bin/sh", IMAGE, "-c", PRE_CAP_COMMAND),
        ],
        capture_output=True,
        check=True,
    )
    return _snapshot(destination)


def _give_back(directory: Path) -> None:
    """The container writes as root; handing the files back lets pytest remove its temporary folders."""
    subprocess.run(
        [
            *("docker", "run", "--rm", "-v", f"{directory}:/x", "--entrypoint", "/bin/sh", IMAGE),
            *("-c", f"chown -R {os.getuid()}:{os.getgid()} /x"),
        ],
        capture_output=True,
        check=True,
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    for folder in ("homes", "dest", "baseline", "shim"):
        (tmp_path / folder).mkdir()
    yield tmp_path
    _give_back(tmp_path)


@pytest.fixture
def script(workspace: Path) -> Path:
    return _render_script(workspace)


def _seed_alice(home: Path) -> None:
    _write(home / "a.txt")
    _write(home / "proj/main.py")
    for name in ALICE_NAMES:
        _write(home / name)
    for name in ALICE_EXCLUDED_FOLDERS:
        _write(home / name)
    with (home / "big.bin").open("wb") as big:
        big.truncate(201 * MIB)
    (home / "link").symlink_to("/etc/passwd")


def _seed_bob(home: Path, now: float) -> None:
    for age, (name, size) in enumerate(BOB_FILES, start=1):
        _write(home / name, size, mtime=now - 60 * age)
    _write(home / "node_modules/huge", 5 * MIB)


def _seed_frank(home: Path, now: float) -> None:
    """One byte over 3 MB: the older file no longer fits next to the newer one."""
    _write(home / "newer", 2 * MIB, mtime=now - 60)
    _write(home / "older", MIB + 1, mtime=now - 120)


def _seed_homes(homes: Path) -> None:
    _seed_alice(homes / "alice")
    _seed_bob(homes / "bob", time.time())
    _write(homes / "carol/notes.txt")
    _write(homes / "carol/sub/deep.txt")
    _write(homes / "dave/report.md")
    _write(homes / "dave/data/table.csv", 4096)
    _seed_frank(homes / "frank", time.time())
    _write(homes / "user/f")
    _write(homes / ".hidden/f")
    _write(homes / "stray.txt")


@pytest.fixture
def two_runs(workspace: Path, script: Path) -> TwoRuns:
    """Run 1 mirrors the seeded homes with a 3 MB cap; run 2 follows a deletion, a new file and a removed home, with the
    same cap written with a leading zero."""
    homes, destination = workspace / "homes", workspace / "dest"
    _seed_homes(homes)
    _write(destination / "sandbox-files/.keepme/x")
    baseline = run_pre_cap_command(homes, workspace / "baseline")
    first = run_mirror(homes, destination, script, "3")
    (homes / "alice/a.txt").unlink()
    _write(homes / "bob/n0", MIB, mtime=time.time())
    shutil.rmtree(homes / "carol")
    time.sleep(1)
    second = run_mirror(homes, destination, script, "03")
    return TwoRuns(first=first, second=second, baseline=baseline)


def _live(files: dict[str, FileState], user: str) -> dict[str, FileState]:
    return {path: state for path, state in files.items() if path.startswith(f"{user}/")}


def _set_aside(files: dict[str, FileState], user: str) -> set[str]:
    """Paths under .deleted/<timestamp>/<user>/, relative to the user's home."""
    return {path.split("/", 3)[3] for path in files if path.startswith(".deleted/") and path.split("/", 3)[2] == user}


def test_homes_under_the_cap_are_mirrored_as_before(two_runs: TwoRuns) -> None:
    """E1: same paths, sizes, mtimes, modes and owners as the pre-cap command."""
    for user in ("alice", "dave"):
        assert _live(two_runs.first.files, user) == _live(two_runs.baseline, user)


def test_excluded_folders_links_and_large_files_are_not_mirrored(two_runs: TwoRuns) -> None:
    """E2"""
    mirrored = _live(two_runs.first.files, "alice")

    for name in ALICE_EXCLUDED:
        assert f"alice/{name}" not in mirrored


def test_unusual_names_are_mirrored(two_runs: TwoRuns) -> None:
    """E3"""
    mirrored = _live(two_runs.first.files, "alice")

    for name in ALICE_NAMES:
        assert f"alice/{name}" in mirrored


def test_a_home_over_the_cap_keeps_the_newest_files_that_fit(two_runs: TwoRuns) -> None:
    """E4: n2 and n5 would push the total over 3 MB; the excluded node_modules does not count."""
    assert set(_live(two_runs.first.files, "bob")) == {"bob/#n1", "bob/n3 |x", "bob/ n4", "bob/new\nline"}
    assert "capped user=bob home_mb=6.0 cap_mb=3 copied_mb=3.0" in two_runs.first.logs


def test_every_capped_home_is_logged(two_runs: TwoRuns) -> None:
    """frank's home is one byte over the cap, so its size is rounded up rather than shown as the cap itself."""
    assert set(_live(two_runs.first.files, "frank")) == {"frank/newer"}
    assert "capped user=bob home_mb=6.0 cap_mb=3 copied_mb=3.0" in two_runs.first.logs
    assert "capped user=frank home_mb=3.1 cap_mb=3 copied_mb=2.0" in two_runs.first.logs
    assert "run finished homes=5 capped=2 failed=0" in two_runs.first.logs


def test_folders_that_are_not_user_homes_are_left_alone(two_runs: TwoRuns) -> None:
    """E5: the sandbox's own account, dot folders and top-level files are not mirrored, nor removed from the bucket."""
    for run in (two_runs.first, two_runs.second):
        assert not any(path.startswith(("user/", ".hidden/", "stray.txt")) for path in run.files)
        assert ".keepme/x" in run.files


def test_a_deleted_file_moves_to_deleted(two_runs: TwoRuns) -> None:
    """E6"""
    assert "alice/a.txt" not in two_runs.second.files
    assert "a.txt" in _set_aside(two_runs.second.files, "alice")


def test_a_new_file_pushes_the_oldest_kept_file_out(two_runs: TwoRuns) -> None:
    """E7"""
    assert set(_live(two_runs.second.files, "bob")) == {"bob/n0", "bob/#n1", "bob/n3 |x", "bob/new\nline"}
    assert " n4" in _set_aside(two_runs.second.files, "bob")
    assert "capped user=bob home_mb=7.0 cap_mb=3 copied_mb=3.0" in two_runs.second.logs


def test_a_cap_with_leading_zeros_is_logged_as_a_plain_number(two_runs: TwoRuns) -> None:
    assert "NOTICE: sandbox-mirror: copying at most 3 MB of each home" in two_runs.second.logs
    assert "run finished homes=4 capped=2 failed=0" in two_runs.second.logs


def test_a_removed_home_moves_to_deleted(two_runs: TwoRuns) -> None:
    """E8: only the move is asserted; an emptied prefix can still be listed for a while."""
    assert _live(two_runs.second.files, "carol") == {}
    assert _set_aside(two_runs.second.files, "carol") == {"notes.txt", "sub/deep.txt"}
    assert "moving removed home user=carol" in two_runs.second.logs


def test_an_empty_homes_volume_moves_nothing(workspace: Path, script: Path) -> None:
    """E9: an empty /home most likely means the volume is not mounted."""
    destination = workspace / "dest"
    _write(destination / "sandbox-files/alice/a.txt")
    _write(destination / "sandbox-files/bob/b.txt")
    before = _snapshot(destination)

    run = run_mirror(workspace / "homes", destination, script, "3")

    assert "ERROR: sandbox-mirror: no homes in /home" in run.logs
    assert "run finished homes=0 capped=0 failed=1" in run.logs
    assert run.files == before


def test_a_cap_smaller_than_every_file_copies_nothing(workspace: Path, script: Path) -> None:
    """E11: erin's copy is moved aside as a whole, without an error."""
    homes, destination = workspace / "homes", workspace / "dest"
    _write(homes / "erin/a.bin", 3 * MIB // 2)
    _write(homes / "erin/b.bin", 2 * MIB)
    assert set(_live(run_mirror(homes, destination, script, "").files, "erin")) == {"erin/a.bin", "erin/b.bin"}

    run = run_mirror(homes, destination, script, "1")

    assert _live(run.files, "erin") == {}
    assert _set_aside(run.files, "erin") == {"a.bin", "b.bin"}
    assert "capped user=erin home_mb=3.5 cap_mb=1 copied_mb=0.0" in run.logs
    assert "run finished homes=1 capped=1 failed=0" in run.logs


def _write_shim(shim: Path) -> None:
    (shim / "rclone").write_text(SHIM, encoding="utf-8")
    (shim / "rclone").chmod(0o755)


def test_a_failed_selection_leaves_the_copy_in_the_bucket(workspace: Path, script: Path) -> None:
    """A sort that fails (a full /tmp, say) would otherwise leave an empty list, which moves the whole copy aside."""
    homes, destination, shim = workspace / "homes", workspace / "dest", workspace / "shim"
    _seed_bob(homes / "bob", time.time())
    before = _live(run_mirror(homes, destination, script, "").files, "bob")
    assert set(before) == {f"bob/{name}" for name, _ in BOB_FILES}
    (shim / "sort").write_text("#!/bin/sh\nexit 4\n", encoding="utf-8")
    (shim / "sort").chmod(0o755)

    run = run_mirror(homes, destination, script, "3", shim)

    assert "ERROR: sandbox-mirror: user=bob step=select exit=4, home left as it is in the bucket" in run.logs
    assert "ERROR: sandbox-mirror: run finished homes=1 capped=1 failed=1" in run.logs
    assert _live(run.files, "bob") == before
    assert _set_aside(run.files, "bob") == set()


@pytest.mark.parametrize("cap", ["", "0", "00"])
def test_no_cap_copies_every_home_in_full_without_measuring(workspace: Path, script: Path, cap: str) -> None:
    """E12"""
    homes, shim = workspace / "homes", workspace / "shim"
    _seed_bob(homes / "bob", time.time())
    _write_shim(shim)

    run = run_mirror(homes, workspace / "dest", script, cap, shim)

    assert "NOTICE: sandbox-mirror: no size cap, every home is copied in full" in run.logs
    assert set(_live(run.files, "bob")) == {f"bob/{name}" for name, _ in BOB_FILES}
    assert "capped user=" not in run.logs
    assert not any(call.startswith("lsf -R") for call in (shim / "calls").read_text(encoding="utf-8").splitlines())


def _start_with(workspace: Path, script: Path, settings: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "run", "--rm", *_docker_args(workspace / "homes", workspace / "dest", script, settings)],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT_SECONDS,
        check=False,
    )


@pytest.mark.parametrize("cap", ["2G", "1.5", "-1", "5 "])
def test_a_cap_that_is_not_a_whole_number_stops_the_mirror(workspace: Path, script: Path, cap: str) -> None:
    """E13"""
    result = _start_with(workspace, script, _settings(cap))

    assert result.returncode == 1
    assert f"ERROR: sandbox-mirror: SANDBOX_MIRROR_MAX_HOME_MB must be a whole number of MB, not '{cap}'" in (
        result.stdout + result.stderr
    )


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        ({"SANDBOX_MIRROR_INTERVAL_SECONDS": "3600"}, "SANDBOX_MIRROR_MAX_HOME_MB must be set, empty for no cap"),
        ({"SANDBOX_MIRROR_MAX_HOME_MB": "3"}, "SANDBOX_MIRROR_INTERVAL_SECONDS must be a number of seconds"),
        (
            {"SANDBOX_MIRROR_INTERVAL_SECONDS": "", "SANDBOX_MIRROR_MAX_HOME_MB": "3"},
            "SANDBOX_MIRROR_INTERVAL_SECONDS must be a number of seconds",
        ),
        (
            {"SANDBOX_MIRROR_INTERVAL_SECONDS": "0", "SANDBOX_MIRROR_MAX_HOME_MB": "3"},
            "SANDBOX_MIRROR_INTERVAL_SECONDS must be at least 1, not '0'",
        ),
        (
            {"SANDBOX_MIRROR_INTERVAL_SECONDS": "00", "SANDBOX_MIRROR_MAX_HOME_MB": "3"},
            "SANDBOX_MIRROR_INTERVAL_SECONDS must be at least 1, not '00'",
        ),
    ],
    ids=["cap-unset", "interval-unset", "interval-empty", "interval-zero", "interval-zeros"],
)
def test_a_missing_setting_stops_the_mirror(
    workspace: Path, script: Path, settings: dict[str, str], error: str
) -> None:
    result = _start_with(workspace, script, settings)

    assert result.returncode == 1
    assert f"ERROR: sandbox-mirror: {error}" in result.stdout + result.stderr


def test_one_failing_home_does_not_stop_the_others(workspace: Path, script: Path) -> None:
    """E14: the shim makes every rclone call for dave fail."""
    homes, destination, shim = workspace / "homes", workspace / "dest", workspace / "shim"
    _write(homes / "alice/a.txt")
    _seed_bob(homes / "bob", time.time())
    _write(homes / "dave/report.md")
    _write_shim(shim)

    run = run_mirror(homes, destination, script, "3", shim, shim_fail="/home/dave")

    assert "ERROR: sandbox-mirror: user=dave step=list exit=3" in run.logs
    assert "alice/a.txt" in run.files
    assert set(_live(run.files, "bob")) == {"bob/#n1", "bob/n3 |x", "bob/ n4", "bob/new\nline"}
    assert "ERROR: sandbox-mirror: run finished homes=3 capped=1 failed=1" in run.logs


@pytest.mark.parametrize("cap", ["", "1"])
def test_copies_agents_made_of_stored_files_are_not_mirrored(workspace: Path, script: Path, cap: str) -> None:
    """Nor do they count towards the cap, or a few large knowledge documents would push out the user's own files."""
    home = workspace / "homes/alice"
    _write(home / "conversations/t1/report.xlsx")
    _write(home / "conversations/t1/copies/.copies.json")
    _write(home / "conversations/t1/copies/knowledge/finance/reports/sales.xlsx", 2 * MIB)
    _write(home / "copies/mine.txt")
    _write(home / "conversations/t1/out/copies/mine.txt")

    run = run_mirror(workspace / "homes", workspace / "dest", script, cap)

    assert set(run.files) == {
        "alice/conversations/t1/report.xlsx",
        "alice/copies/mine.txt",
        "alice/conversations/t1/out/copies/mine.txt",
    }
    assert "capped user=" not in run.logs
