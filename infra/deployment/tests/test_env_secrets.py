"""No secret is shared between deployments: setup-env.sh fills both templates with fresh values, check-env-secrets.sh
refuses what the repository once published, and the dev env check keeps literals out of the public template.

Run with: uv run pytest infra/deployment/tests/test_env_secrets.py
"""

import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from dotenv import dotenv_values

DEPLOYMENT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = DEPLOYMENT_DIR.parents[1]
sys.path.insert(0, str(DEPLOYMENT_DIR))

from dev_env_secret_check import check_dev_env_secrets  # noqa: E402

TEMPLATES = [".env.dev", ".env.prod"]
GENERATED_PLACEHOLDER = re.compile(r"REPLACE_WITH_(RANDOM_STRING|64_HEX_CHARS|RANDOM_UUID|FERNET_KEY|LANGFUSE_)")
OPEN_WEBUI_SIGNING_SECRET_MIN_LENGTH = 64
RANDOM_STRING_SAMPLES = 100
PUBLISHED_MASTER_KEY_SHA256 = "6266b9d2ea13029f9c84352b22bdf94fc77d496912632510515564532c574fcf"
STAND_IN_MASTER_KEY = "stand-in-for-the-published-key"
PUBLISHED_SERVICE_ACCOUNT_ID = "OPENWEBUI_SERVICE_ACCOUNT_ID='00000000-0000-4000-a000-000000000001'"


def _run_script(name: str, *args: str, cwd: Path) -> subprocess.CompletedProcess:
    shutil.copy(REPO_ROOT / name, cwd / name)
    return subprocess.run(["bash", name, *args], cwd=cwd, capture_output=True, text=True, check=False)


def _generate_env(template: str, directory: Path) -> Path:
    directory.mkdir(exist_ok=True)
    shutil.copy(REPO_ROOT / template, directory / "template")
    result = _run_script("setup-env.sh", "-t", "template", "-o", ".env", cwd=directory)
    assert result.returncode == 0, result.stderr
    return directory / ".env"


def _generated_names(template: str) -> set[str]:
    values = dotenv_values(REPO_ROOT / template, interpolate=False)
    return {name for name, value in values.items() if value and GENERATED_PLACEHOLDER.search(value)}


@pytest.mark.parametrize("template", TEMPLATES)
def test_every_checkout_gets_its_own_secrets(template: str, tmp_path: Path) -> None:
    first = dotenv_values(_generate_env(template, tmp_path / "first"), interpolate=False)
    second = dotenv_values(_generate_env(template, tmp_path / "second"), interpolate=False)
    names = _generated_names(template)

    assert names
    assert not [name for name in names if GENERATED_PLACEHOLDER.search(first[name] or "")]
    assert not [name for name in names if first[name] == second[name]]
    assert len({first[name] for name in names}) == len(names)


@pytest.mark.parametrize("template", TEMPLATES)
def test_generated_secrets_have_the_format_their_service_requires(template: str, tmp_path: Path) -> None:
    env = dotenv_values(_generate_env(template, tmp_path), interpolate=False)

    assert len(env["AUTH_OPEN_WEBUI_SIGNING_SECRET"]) >= OPEN_WEBUI_SIGNING_SECRET_MIN_LENGTH
    Fernet(env["AIHUB_CONFIG_ENCRYPTION_KEY"])


def test_values_derived_from_a_generated_secret_carry_it(tmp_path: Path) -> None:
    env = dotenv_values(_generate_env(".env.dev", tmp_path), interpolate=False)

    assert env["LITE_LLM_PROXY_API_KEY"] == env["LITELLM_MASTER_KEY"]
    assert env["MINERU_VLM_SERVER_API_KEY"] == env["LITELLM_MASTER_KEY"]
    assert f":{env['MONGO_PASSWORD']}@" in env["MONGO_CONNECTION_STRING"]
    assert not [name for name, value in env.items() if value and "${" in value]


def test_random_strings_start_with_a_letter(tmp_path: Path) -> None:
    """NATS reads a token like `12-…` as a date and refuses to start; a CLI reads a leading `-` as an option."""
    (tmp_path / "template").write_text(
        "".join(f"V{index}='REPLACE_WITH_RANDOM_STRING'\n" for index in range(RANDOM_STRING_SAMPLES)), encoding="utf-8"
    )

    result = _run_script("setup-env.sh", "-t", "template", "-o", ".env", cwd=tmp_path)

    values = dotenv_values(tmp_path / ".env", interpolate=False).values()
    assert result.returncode == 0, result.stderr
    assert len(values) == RANDOM_STRING_SAMPLES
    assert not [value for value in values if not value or not value[0].isalpha()]


def test_an_existing_env_is_kept(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("SUPERUSER_PASSWORD='mine'\n", encoding="utf-8")
    shutil.copy(REPO_ROOT / ".env.dev", tmp_path / "template")

    result = _run_script("setup-env.sh", "-t", "template", "-o", ".env", cwd=tmp_path)

    assert result.returncode != 0
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "SUPERUSER_PASSWORD='mine'\n"


@pytest.mark.parametrize("template", TEMPLATES)
def test_the_published_secret_check_passes_a_generated_env(template: str, tmp_path: Path) -> None:
    _generate_env(template, tmp_path)

    result = _run_script("check-env-secrets.sh", ".env", cwd=tmp_path)

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "assignment",
    [
        "SUPERUSER_PASSWORD='admin'",
        'SUPERUSER_PASSWORD="admin"',
        "SUPERUSER_PASSWORD=admin",
        "SUPERUSER_PASSWORD=admin\r",
        "SUPERUSER_PASSWORD=admin # initial password",
        "SUPERUSER_PASSWORD='admin' # initial password",
        "SUPERUSER_PASSWORD = admin ",
        "  export SUPERUSER_PASSWORD=admin",
        "SUPERUSER_PASSWORD: admin",
        "\ufeffSUPERUSER_PASSWORD=admin",
    ],
)
def test_the_published_secret_check_names_a_published_value(assignment: str, tmp_path: Path) -> None:
    (tmp_path / ".env").write_bytes(f"{assignment}\nDOMAIN='example.com'\n".encode())

    result = _run_script("check-env-secrets.sh", ".env", cwd=tmp_path)

    assert result.returncode == 1
    assert "SUPERUSER_PASSWORD" in result.stderr
    assert "DOMAIN" not in result.stderr


@pytest.mark.parametrize(
    "assignment",
    ["SUPERUSER_PASSWORD='admin#1'", "SUPERUSER_PASSWORD=admin#1", "# SUPERUSER_PASSWORD=admin", "SUPERUSER_PASSWORD="],
)
def test_the_published_secret_check_passes_other_values(assignment: str, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(f"{assignment}\n", encoding="utf-8")

    result = _run_script("check-env-secrets.sh", ".env", cwd=tmp_path)

    assert result.returncode == 0, result.stderr


def test_the_published_secret_check_refuses_a_template_nobody_generated(tmp_path: Path) -> None:
    shutil.copy(REPO_ROOT / ".env.prod", tmp_path / ".env")

    result = _run_script("check-env-secrets.sh", ".env", cwd=tmp_path)

    assert result.returncode == 1
    assert not [name for name in _generated_names(".env.prod") if name not in result.stderr]


def _check_with_stand_in_master_key(directory: Path) -> subprocess.CompletedProcess:
    """Keeps the published key out of the repository: the script gets the hash of a stand-in in its place."""
    script = (REPO_ROOT / "check-env-secrets.sh").read_text(encoding="utf-8")
    assert script.count(PUBLISHED_MASTER_KEY_SHA256) == 1
    stand_in = hashlib.sha256(f"LITELLM_MASTER_KEY={STAND_IN_MASTER_KEY}".encode()).hexdigest()
    (directory / "check.sh").write_bytes(script.replace(PUBLISHED_MASTER_KEY_SHA256, stand_in).encode())
    return subprocess.run(["bash", "check.sh", ".env"], cwd=directory, capture_output=True, text=True, check=False)


def test_a_published_litellm_master_key_warns_without_stopping_the_upgrade(tmp_path: Path) -> None:
    """LiteLLM encrypts its stored credentials with the master key, so changing it on a running deployment loses them."""
    (tmp_path / ".env").write_text(f"LITELLM_MASTER_KEY='{STAND_IN_MASTER_KEY}'\n", encoding="utf-8")

    result = _check_with_stand_in_master_key(tmp_path)

    assert result.returncode == 0
    assert "LITELLM_MASTER_KEY is public, but do not change it" in result.stderr
    assert "ERROR" not in result.stderr
    assert "OK" not in result.stdout


def test_a_published_litellm_master_key_is_not_among_the_secrets_to_rotate(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        f"LITELLM_MASTER_KEY='{STAND_IN_MASTER_KEY}'\nSUPERUSER_PASSWORD='admin'\n", encoding="utf-8"
    )

    result = _check_with_stand_in_master_key(tmp_path)

    to_rotate = result.stderr.partition("WARNING")[0]
    assert result.returncode == 1
    assert "holds 1 secret(s)" in to_rotate
    assert "LITELLM_MASTER_KEY" not in to_rotate
    assert "LITELLM_MASTER_KEY is public, but do not change it" in result.stderr


def test_a_litellm_master_key_nobody_generated_stops_the_upgrade(tmp_path: Path) -> None:
    """env-guard keeps Traefik and Keycloak from starting with a placeholder, so the upgrade must not go on."""
    (tmp_path / ".env").write_text("LITELLM_MASTER_KEY='REPLACE_WITH_RANDOM_STRING'\n", encoding="utf-8")

    result = _run_script("check-env-secrets.sh", ".env", cwd=tmp_path)

    assert result.returncode == 1
    assert "LITELLM_MASTER_KEY: still a placeholder" in result.stderr
    assert "do not change it" not in result.stderr


def test_the_openwebui_service_account_id_is_no_secret(tmp_path: Path) -> None:
    """OpenWebUI keeps one account per email, so a new ID for the same service email would never be created."""
    (tmp_path / ".env").write_text(f"{PUBLISHED_SERVICE_ACCOUNT_ID}\n", encoding="utf-8")

    result = _run_script("check-env-secrets.sh", ".env", cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert not result.stderr


def test_the_committed_dev_template_holds_no_literal_secret() -> None:
    assert check_dev_env_secrets(REPO_ROOT / ".env.dev", REPO_ROOT / ".env.prod")


@pytest.mark.parametrize(
    "assignment",
    [
        "POSTGRES_PASSWORD='literal'",
        "SOME_NEW_SERVICE_TOKEN='literal'",
        "SOME_NEW_SERVICE_SALT='literal'",
        "AWS_SECRET_ACCESS_KEY='literal'",
        "SOME_NEW_SERVICE_KEY='literal${POSTGRES_USER}'",
        "MONGO_CONNECTION_STRING='mongodb://admin:literal@localhost:27017/'",
        "export SOME_NEW_SERVICE_KEY = literal",
    ],
)
def test_a_literal_secret_in_the_dev_template_is_reported(
    assignment: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dev_env = tmp_path / ".env.dev"
    dev_env.write_text(f"{assignment}\n", encoding="utf-8")

    assert not check_dev_env_secrets(dev_env, REPO_ROOT / ".env.prod")
    assert re.search(r"[A-Z_]{5,}", assignment).group() in capsys.readouterr().out


@pytest.mark.parametrize(
    "assignment",
    [
        "SOME_NEW_SERVICE_KEY='' # bring your own",
        "SOME_NEW_SERVICE_KEY='XXX'",
        "SOME_NEW_SERVICE_KEY='${POSTGRES_PASSWORD}'",
        "SOME_NEW_SERVICE_URL='postgres://${POSTGRES_USER}:${POSTGRES_PASSWORD}@localhost/db'",
        "SOME_NEW_SERVICE_URL='http://localhost:8080/users/@me'",
        "S3_NEW_ACCESS_KEY='admin'",
    ],
)
def test_a_dev_template_without_literal_secrets_passes(assignment: str, tmp_path: Path) -> None:
    dev_env = tmp_path / ".env.dev"
    dev_env.write_text(f"{assignment}\n", encoding="utf-8")

    assert check_dev_env_secrets(dev_env, REPO_ROOT / ".env.prod")
