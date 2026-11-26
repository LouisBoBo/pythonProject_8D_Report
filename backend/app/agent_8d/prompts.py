"""加载 Dify 同源 system prompt。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

_PROMPTS = Path(__file__).resolve().parents[3] / "dify" / "prompts"


def _read_prompt(name: str, fallback: str) -> str:
    path = _PROMPTS / name
    # mtime 参与缓存键，改 md 后自动失效
    mtime = path.stat().st_mtime if path.is_file() else 0.0
    return _read_prompt_cached(name, mtime, fallback)


@lru_cache
def _read_prompt_cached(name: str, _mtime: float, fallback: str) -> str:
    path = _PROMPTS / name
    return path.read_text(encoding="utf-8") if path.is_file() else fallback


def load_system_pcb_8d() -> str:
    return _read_prompt(
        "system_pcb_8d.md",
        "你是资深 PCB 品质工程师，只输出 8D JSON。根因引用知识图谱，业务事实引用 MES。",
    )


def load_system_evaluate_8d() -> str:
    return _read_prompt(
        "system_evaluate_8d.md",
        "你是 8D 评审官，只输出评估 JSON。校验 MES 事实与图谱根因。",
    )
