"""The sandbox mirror runs a mounted script instead of an inline command, so every compose variant must mount the file
the generator writes, pass both settings through, and keep the lines an external deployment repo greps for.

Run with: uv run pytest infra/deployment/tests/test_sandbox_mirror_wiring.py
"""

import hashlib
import re
import subprocess
from pathlib import Path

import pytest
import yaml

DEPLOYMENT_DIR = Path(__file__).resolve().parents[1]
INFRA_DIR = DEPLOYMENT_DIR.parent
TEMPLATE = DEPLOYMENT_DIR / "templates/configs/sandbox-mirror.sh.j2"
SCRIPT = INFRA_DIR / "configs/sandbox-mirror/sandbox-mirror.sh"
SCRIPT_IN_CONTAINER = "/usr/local/bin/sandbox-mirror.sh"
STAGES = ["dev", "local", "build", "nightly", "latest"]


def _compose_text(stage: str, hardware: str) -> str:
    return (INFRA_DIR / f"docker-compose.{stage}{hardware}.yml").read_text(encoding="utf-8")


def _sandbox_mirror(stage: str, hardware: str) -> dict:
    return yaml.safe_load(_compose_text(stage, hardware))["services"]["sandbox-mirror"]


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("hardware", ["", ".gpu"])
def test_the_mirror_runs_the_mounted_script(stage: str, hardware: str) -> None:
    service = _sandbox_mirror(stage, hardware)
    selinux_label = ",z" if stage == "dev" else ""

    assert service["entrypoint"] == ["/bin/sh", SCRIPT_IN_CONTAINER]
    assert "command" not in service
    assert f"./configs/sandbox-mirror/sandbox-mirror.sh:{SCRIPT_IN_CONTAINER}:ro{selinux_label}" in service["volumes"]


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("hardware", ["", ".gpu"])
def test_the_mirror_gets_both_settings_from_env(stage: str, hardware: str) -> None:
    environment = _sandbox_mirror(stage, hardware)["environment"]

    assert environment["SANDBOX_MIRROR_INTERVAL_SECONDS"] == "${SANDBOX_MIRROR_INTERVAL_SECONDS}"
    assert environment["SANDBOX_MIRROR_MAX_HOME_MB"] == "${SANDBOX_MIRROR_MAX_HOME_MB}"


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("hardware", ["", ".gpu"])
def test_container_name_and_image_open_the_service_block(stage: str, hardware: str) -> None:
    """A deployment repo reads the mirror's image with `grep -A 3 '^  sandbox-mirror:$'`."""
    lines = _compose_text(stage, hardware).splitlines()
    first_lines = lines[lines.index("  sandbox-mirror:") + 1 :][:3]

    assert any(re.match(r"^    container_name: sandbox-mirror$", line) for line in first_lines)
    assert any(re.match(r"^    image: \S+rclone:\S+$", line) for line in first_lines)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("hardware", ["", ".gpu"])
def test_the_mirror_carries_the_digest_of_the_script(stage: str, hardware: str) -> None:
    """A release that changes only the bind-mounted script must still change the service, or compose keeps the old
    container running the old script."""
    digest = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()[:16]

    assert _sandbox_mirror(stage, hardware)["labels"] == {"aihub.sandbox-mirror-digest": f"sha256:{digest}"}


def test_the_generated_script_is_the_template() -> None:
    """The template holds no Jinja constructs, so a `{#` in shell code cannot silently drop lines from the script."""
    assert SCRIPT.read_bytes() == TEMPLATE.read_bytes()


def test_the_script_is_valid_posix_sh() -> None:
    subprocess.run(["sh", "-n", str(SCRIPT)], check=True)
