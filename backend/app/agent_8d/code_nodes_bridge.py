"""将仓库根下 dify/code_nodes 挂入 import 路径，保证与 Dify 粘贴版同源。"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

_CODE_NODES = Path(__file__).resolve().parents[3] / "dify" / "code_nodes"
_CODE_NODES_STR = str(_CODE_NODES)
_CACHED: dict[str, Any] | None = None
_CACHED_MTIME = 0.0

_MODULE_NAMES = (
    "agent_update_loop_state",
    "build_d4_context",
    "compose_llm_prompt",
    "finalize_agent_output",
    "parse_8d_json",
    "parse_data_bundle",
    "parse_evaluation_json",
    "prepare_revision_brief",
)


def ensure_code_nodes_path() -> Path:
    if not _CODE_NODES.is_dir():
        raise RuntimeError(f"找不到 code_nodes 目录: {_CODE_NODES}")
    if _CODE_NODES_STR not in sys.path:
        sys.path.insert(0, _CODE_NODES_STR)
    return _CODE_NODES


def _code_nodes_mtime() -> float:
    latest = 0.0
    for path in _CODE_NODES.glob("*.py"):
        try:
            latest = max(latest, path.stat().st_mtime)
        except OSError:
            continue
    return latest


def import_code_nodes(*, force: bool = False) -> dict[str, Any]:
    """延迟导入全部确定性节点模块。

    监视 dify/code_nodes/*.py 的 mtime；变更后自动 reload（uvicorn 默认只监视 backend/）。
    """
    global _CACHED, _CACHED_MTIME
    ensure_code_nodes_path()
    mtime = _code_nodes_mtime()
    if not force and _CACHED is not None and mtime <= _CACHED_MTIME:
        return _CACHED

    mods: dict[str, Any] = {}
    for name in _MODULE_NAMES:
        if name in sys.modules:
            mods[name] = importlib.reload(sys.modules[name])
        else:
            mods[name] = importlib.import_module(name)

    _CACHED = {
        "parse_data_bundle": mods["parse_data_bundle"],
        "build_d4_context": mods["build_d4_context"],
        "compose_llm_prompt": mods["compose_llm_prompt"],
        "parse_8d_json": mods["parse_8d_json"],
        "parse_evaluation_json": mods["parse_evaluation_json"],
        "prepare_revision_brief": mods["prepare_revision_brief"],
        "agent_update_loop_state": mods["agent_update_loop_state"],
        "finalize_agent_output": mods["finalize_agent_output"],
    }
    _CACHED_MTIME = mtime
    return _CACHED
