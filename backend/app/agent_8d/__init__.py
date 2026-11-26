"""LangGraph + DeepAgents 企业级 8D 编排。

控制面：LangGraph（对齐 Dify 确定性链路）
智能体：DeepAgents Writer / Evaluator（仅 LLM 环节）
规则：复用 dify/code_nodes 与 d4_defect_rules.yaml
"""

from __future__ import annotations

from app.agent_8d.runner import Agent8DResult, run_8d

__all__ = ["Agent8DResult", "run_8d"]
