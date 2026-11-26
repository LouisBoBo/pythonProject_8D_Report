"""LangGraph 状态 — 对齐 Dify Loop 8 变量 + MES/D4 上下文。"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class Agent8DState(TypedDict, total=False):
    # 输入
    part_no: str
    abnormal_reason: str
    max_agent_rounds: str
    thread_id: str

    # MES / D1–D3 / D4
    bundle_json: str
    problem_summary: str
    mes_context: dict[str, Any]
    mes_context_json: str
    d4_context: dict[str, Any]
    d4_context_json: str
    report_skeleton_json: str

    # Loop 8 变量（与 Dify Assigner 对齐）
    agent_round: str
    revision_brief: str
    revision_targets_json: str
    previous_report_json: str
    qualified: str
    report_json: str
    evaluation_json: str
    total_score: str
    parse_message: str

    # 本轮中间量
    llm_user_prompt: str
    llm_raw_output: str
    eval_raw_output: str
    should_continue: str
    agent_round_next: str

    # 出口
    final_report_json: str
    final_message: str
    agent_iterations: str
    evaluation_message: str

    # 跨轮最优草稿（防止后轮分数回落导致「有稿却失败」）
    best_total_score: str
    best_report_json: str
    best_evaluation_json: str
    best_qualified: str

    # 可追溯
    round_logs: Annotated[list[dict[str, Any]], operator.add]
    error: str
