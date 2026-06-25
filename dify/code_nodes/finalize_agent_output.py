"""Dify 代码节点 — 智能体 Loop 结束后：仅合格时输出 report_json。

入参:
  qualified           string  Loop 变量 qualified（最后一轮评估结果）
  report_json         string  Loop 变量 report_json
  total_score         string  Loop 变量 total_score
  evaluation_json     string  Loop 变量 evaluation_json
  parse_message       string  Loop 变量 parse_message
  agent_round         string  Loop 变量 agent_round（实际迭代轮次）
  max_agent_rounds    string  开始.max_agent_rounds

出参:
  report_json         string  合格时有值，否则空
  message             string
  evaluation_json     string
  total_score         string
  qualified           string
  evaluation_message  string
  agent_iterations    string  实际迭代轮数
"""

from __future__ import annotations

from typing import Any


def _as_str(value: Any, default: str = "") -> str:
    """Dify 可能传入 number，统一转 str 再 strip。"""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip() or default
    return str(value).strip() or default


def main(
    qualified: Any = "",
    report_json: Any = "",
    total_score: Any = "0",
    evaluation_json: Any = "",
    parse_message: Any = "",
    agent_round: Any = "1",
    max_agent_rounds: Any = "5",
) -> dict[str, str]:
    q = _as_str(qualified)
    score = _as_str(total_score, "0")
    rnd = _as_str(agent_round, "1")
    max_r = _as_str(max_agent_rounds, "5")
    rep = _as_str(report_json)
    eval_json = _as_str(evaluation_json)
    parse_msg = _as_str(parse_message)

    if q == "合格":
        return {
            "report_json": rep,
            "message": parse_msg or "成功",
            "evaluation_json": eval_json,
            "total_score": score,
            "qualified": "合格",
            "evaluation_message": "成功",
            "agent_iterations": rnd,
        }

    return {
        "report_json": "",
        "message": f"智能体循环 {rnd}/{max_r} 轮后仍未合格（{score} 分），报告不予输出",
        "evaluation_json": eval_json,
        "total_score": score,
        "qualified": "不合格",
        "evaluation_message": f"未达合格线 85（{score} 分）",
        "agent_iterations": rnd,
    }
