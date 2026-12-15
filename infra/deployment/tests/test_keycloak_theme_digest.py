"""Production Keycloak keeps the login theme's texts until it restarts, and the image tag rarely changes, so a release
that changes only the theme never restarts it. The keycloak service carries a digest of the theme as a label: a new
theme changes the service definition, and `docker compose up` recreates the container.

Run with: uv run pytest infra/deployment/tests/test_keycloak_theme_digest.py
"""

import shutil
import sys
from pathlib import Path

import pytest
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

DEPLOYMENT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOYMENT_DIR))

import generate_compose

INFRA_DIR = DEPLOYMENT_DIR.parent
THEME_DIR = INFRA_DIR / generate_compose.KEYCLOAK_THEME_DIR
DIGEST_LABEL = "aihub.keycloak-theme-digest="


def _environment(deployment_dir: Path) -> Environment:
    """Renders the theme as generate_compose.main does: select_autoescape escapes only .html and .xml templates."""
    return Environment(
        loader=FileSystemLoader(deployment_dir), keep_trailing_newline=True, autoescape=select_autoescape()
    )


def _keycloak_labels(compose_name: str) -> list[str]:
    """Reads the generated compose file; CI's compose consistency check keeps it equal to the template's output."""
    compose = yaml.safe_load((INFRA_DIR / compose_name).read_text(encoding="utf-8"))
    return compose["services"]["keycloak"].get("labels", [])


def _theme_sources() -> list[str]:
    sources = [
        template_path
        for template_path, output_dir, _ in generate_compose.CONFIG_SPECS
        if Path(output_dir).is_relative_to(generate_compose.KEYCLOAK_THEME_DIR)
    ]
    sources += [
        src_rel
        for src_rel, dst_rel, _ in generate_compose.STATIC_COPY_FILES
        if Path(dst_rel).is_relative_to(generate_compose.KEYCLOAK_THEME_DIR)
    ]
    return sources


@pytest.fixture
def config_data() -> dict:
    return generate_compose.load_config()


def test_digest_covers_exactly_the_mounted_theme(config_data: dict) -> None:
    """A theme file the digest missed could change without restarting Keycloak."""
    theme_files = generate_compose.keycloak_theme_files(_environment(DEPLOYMENT_DIR), config_data)
    mounted = {
        path.relative_to(INFRA_DIR).as_posix(): path.read_bytes() for path in THEME_DIR.rglob("*") if path.is_file()
    }

    assert theme_files == mounted


def test_a_changed_theme_text_changes_the_digest(
    config_data: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    released_digest = generate_compose.keycloak_theme_digest(_environment(DEPLOYMENT_DIR), config_data)
    for source in _theme_sources():
        (tmp_path / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(DEPLOYMENT_DIR / source, tmp_path / source)
    monkeypatch.setattr(generate_compose, "DEPLOYMENT_DIR", tmp_path)
    copied_digest = generate_compose.keycloak_theme_digest(_environment(tmp_path), config_data)

    messages = tmp_path / "templates/configs/keycloak-theme-messages_en.properties"
    messages.write_text(messages.read_text(encoding="utf-8") + "loginAccountTitle=Welcome\n", encoding="utf-8")

    assert copied_digest == released_digest
    assert generate_compose.keycloak_theme_digest(_environment(tmp_path), config_data) != released_digest


@pytest.mark.parametrize("stage", ["local", "build", "nightly", "latest"])
@pytest.mark.parametrize("hardware", ["", ".gpu"])
def test_deployed_keycloak_is_labelled_with_the_theme_digest(stage: str, hardware: str, config_data: dict) -> None:
    digest = generate_compose.keycloak_theme_digest(_environment(DEPLOYMENT_DIR), config_data)

    assert f"{DIGEST_LABEL}{digest}" in _keycloak_labels(f"docker-compose.{stage}{hardware}.yml")


@pytest.mark.parametrize("hardware", ["", ".gpu"])
def test_dev_keycloak_needs_no_theme_digest(hardware: str) -> None:
    """start-dev caches no theme, so a dev edit shows on the next page load without a restart."""
    labels = _keycloak_labels(f"docker-compose.dev{hardware}.yml")

    assert not any(label.startswith(DIGEST_LABEL) for label in labels)
