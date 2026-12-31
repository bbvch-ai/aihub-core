import json
from pathlib import Path
from unittest.mock import patch

import pytest

from swiss_ai_hub.core.infrastructure.openwebui.mods.openwebui_mod_bundles import OpenWebuiModBundles
from swiss_ai_hub.core.infrastructure.openwebui.mods.openwebui_mod_package import OpenWebuiModPackage

pytestmark = pytest.mark.unit


class TestOpenWebuiModBundles:
    @staticmethod
    def write_mod(directory: Path, mod_id: str) -> None:
        directory.mkdir()
        (directory / "mod.json").write_text(
            json.dumps(
                {
                    "format": 1,
                    "id": mod_id,
                    "name": mod_id,
                    "version": "1",
                    "frontend": "main.js",
                }
            )
        )
        (directory / "main.js").write_text("export function activate() {}")

    def test_new_manifest_is_discovered_without_registration(
        self,
        bundled_packages: None,
    ) -> None:
        directory = OpenWebuiModBundles.directory()
        assert set(OpenWebuiModBundles.packages()) == {"builtin-default", "builtin-optional"}
        (directory / "not-a-mod").mkdir()
        self.write_mod(directory / "another-mod", "new-builtin")
        assert OpenWebuiModBundles.names() == ("another-mod", "default-example", "optional-example")
        assert set(OpenWebuiModBundles.packages()) == {"builtin-default", "builtin-optional", "new-builtin"}

    def test_duplicate_manifest_ids_are_rejected(self, bundled_packages: None) -> None:
        self.write_mod(OpenWebuiModBundles.directory() / "duplicate", "builtin-default")
        with pytest.raises(ValueError, match="Duplicate bundled mod ID: builtin-default"):
            OpenWebuiModBundles.packages()

    def test_cached_parsing_returns_independent_packages(self, bundled_packages: None) -> None:
        OpenWebuiModBundles._package.cache_clear()
        with patch.object(OpenWebuiModPackage, "from_zip", wraps=OpenWebuiModPackage.from_zip) as parse:
            first = OpenWebuiModBundles.packages()
            first["builtin-default"].manifest.default_settings["text"]["en"] = "Changed"
            first["builtin-default"].manifest.id = "changed"
            first["builtin-default"].files["frontend.js"] = b"changed"
            second = OpenWebuiModBundles.packages()
        assert parse.call_count == 2
        assert second["builtin-default"].manifest.id == "builtin-default"
        assert second["builtin-default"].manifest.default_settings["text"]["en"] == "Default fixture text"
        assert second["builtin-default"].files["frontend.js"] == b"export function activate() {}"

    @pytest.mark.parametrize("name", ["../default-example", "/default-example", "not-installed"])
    def test_source_requires_a_discovered_directory(self, bundled_packages: None, name: str) -> None:
        with pytest.raises(ValueError, match="Unknown bundled mod"):
            OpenWebuiModBundles.source(name)
