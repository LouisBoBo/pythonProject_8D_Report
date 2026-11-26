"""LangGraph checkpointer：开发 MemorySaver；可按配置扩展。"""

from __future__ import annotations

from functools import lru_cache

from langgraph.checkpoint.memory import MemorySaver


@lru_cache
def get_checkpointer() -> MemorySaver:
    return MemorySaver()
