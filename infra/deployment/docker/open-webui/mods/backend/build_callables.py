import json
import sys
from importlib.util import cache_from_source
from pathlib import Path

from aihub_mods.callable_loader import CallableLoader
from aihub_mods.callable_transform import CallableTransform


class CallableBuild:
    """Bake the catalog and dispatchers into the image without importing native modules."""

    @staticmethod
    def build(root: Path, catalog_path: Path) -> None:
        if not root.is_dir():
            raise FileNotFoundError(root)
        catalog = CallableTransform.catalog(root)
        # The base image's bytecode has no dispatchers, even when its source metadata matches.
        for path in root.rglob("*.pyc"):
            path.unlink()
        for path in sorted(root.rglob("*.py")):
            parts = path.relative_to(root).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if not parts or not all(part.isidentifier() for part in parts):
                continue
            module = "open_webui." + ".".join(parts)
            for optimization in ("", "1", "2"):
                Path(cache_from_source(str(path), optimization=optimization)).unlink(missing_ok=True)
            CallableLoader(module, str(path)).get_code(module)
            if not Path(cache_from_source(str(path))).is_file():
                raise RuntimeError(f"Could not build native callable bytecode: {path}")
        catalog_path.write_text(json.dumps(catalog, sort_keys=True))


if __name__ == "__main__":
    sys.dont_write_bytecode = False
    CallableBuild.build(Path(sys.argv[1]), Path(__file__).with_name("callables.json"))
