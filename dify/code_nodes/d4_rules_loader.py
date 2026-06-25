"""D4 规则加载 — 复用 build_d4_context 内联实现（FastAPI 用）。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_CODE = Path(__file__).resolve().parent / "build_d4_context.py"


def _mod():
    name = "_build_d4_context_loader"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _CODE)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 {_CODE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules[name] = module
    return module


def load_rules_pack(**kwargs):
    return _mod().load_rules_pack(**kwargs)


def load_rules_and_default(**kwargs):
    return _mod().load_rules_and_default(**kwargs)


def rules_yaml_path():
    return _mod()._RULES_YAML_PATH
