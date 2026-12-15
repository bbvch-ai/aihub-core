from importlib.machinery import SourceFileLoader
from types import CodeType

from aihub_mods.callable_transform import CallableTransform


class CallableLoader(SourceFileLoader):
    def source_to_code(self, data: bytes, path: str, *, _optimize: int = -1) -> CodeType:
        tree = CallableTransform(self.name).transform(data, path)
        return compile(tree, path, "exec", dont_inherit=True, optimize=_optimize)
