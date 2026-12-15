import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import cache_from_source
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from aihub_mods import callable_imports
from aihub_mods.build_callables import CallableBuild
from aihub_mods.callable_loader import CallableLoader
from aihub_mods.callable_registry import CallableRegistry
from aihub_mods.callable_transform import CallableTransform


class CallableBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "fixture.py"
        self.catalog = self.root / "callables.json"
        self.module = "open_webui.fixture"
        self.source.write_text("def value(): return 'native'\nalias = value\n")

    def test_build_replaces_native_bytecode_and_reuses_instrumentation(self) -> None:
        token = CallableRegistry.active.set({self.module + ":value": (lambda next: "mod-" + next(),)})
        self.addCleanup(CallableRegistry.active.reset, token)
        with tempfile.TemporaryDirectory() as external_cache:
            for prefix in (None, external_cache):
                with self.subTest(cache_prefix=prefix), patch.object(sys, "pycache_prefix", prefix):
                    for optimization in (0, 1, 2):
                        py_compile.compile(str(self.source), optimize=optimization, doraise=True)
                    CallableBuild.build(self.root, self.catalog)
                    for optimization in ("", "1", "2"):
                        if optimization != str(sys.flags.optimize or ""):
                            self.assertFalse(
                                Path(cache_from_source(str(self.source), optimization=optimization)).exists()
                            )
                    self.assertEqual(json.loads(self.catalog.read_bytes()), CallableTransform.catalog(self.root))
                    with patch.object(
                        CallableTransform, "transform", side_effect=AssertionError("Bytecode was not reused")
                    ):
                        for loader_type in (CallableLoader, SourceFileLoader):
                            module = ModuleType(self.module)
                            loader_type(self.module, str(self.source)).exec_module(module)
                            self.assertEqual(module.alias(), "mod-native")
                            self.assertIs(module.alias, module.value)

    def test_build_does_not_import_optional_modules(self) -> None:
        marker = self.root / "executed"
        self.source.write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
            "import unavailable_dependency\ndef value(): pass\n"
        )
        CallableBuild.build(self.root, self.catalog)
        self.assertFalse(marker.exists())
        self.assertIn(self.module + ":value", json.loads(self.catalog.read_bytes()))

    def test_missing_or_stale_bytecode_is_transformed_on_import(self) -> None:
        CallableBuild.build(self.root, self.catalog)
        Path(cache_from_source(str(self.source))).unlink()
        loader = CallableLoader(self.module, str(self.source))
        self.assertIn(CallableTransform.ALIAS, loader.get_code(self.module).co_names)
        self.source.write_text("def replacement(): return 'changed native source'\n")
        code = loader.get_code(self.module)
        self.assertIn(CallableTransform.ALIAS, code.co_names)
        self.assertIn("replacement", code.co_names)

    def test_fresh_worker_loads_built_catalog_and_bytecode_without_transforming(self) -> None:
        native = self.root / "open_webui"
        native.mkdir()
        (native / "__init__.py").write_text("")
        (native / "fixture.py").write_bytes(self.source.read_bytes())
        adapter = self.root / "aihub_mods"
        shutil.copytree(
            Path(callable_imports.__file__).parent,
            adapter,
            ignore=shutil.ignore_patterns("__pycache__", "callables.json"),
        )
        CallableBuild.build(native, adapter / "callables.json")
        probe = """
from unittest.mock import patch
from aihub_mods.callable_imports import CallableImports
from aihub_mods.callable_registry import CallableRegistry
from aihub_mods.callable_transform import CallableTransform
with patch.object(CallableTransform, 'catalog', side_effect=AssertionError('Catalog rebuilt')), \\
     patch.object(CallableTransform, 'transform', side_effect=AssertionError('Bytecode rebuilt')):
    CallableImports.install()
    assert 'open_webui.fixture:value' in CallableRegistry.catalog
    from open_webui.fixture import alias
    CallableRegistry.active.set({'open_webui.fixture:value': (lambda next: 'mod-' + next(),)})
    assert alias() == 'mod-native'
"""
        environment = {**os.environ, "PYTHONPATH": os.pathsep.join((str(self.root), os.environ.get("PYTHONPATH", "")))}
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=self.root, env=environment, check=False, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
