"""Dify 代码节点 — Loop 每轮结束：汇总评估结果并计算下一轮 Loop 变量。

接在 prepare_revision_brief 之后，供 Variable Assigner 写回 Loop 变量。

入参:
  report_json         string  parse_8d_json.report_json
  evaluation_json     string  parse_evaluation_json.evaluation_json
  total_score         string  parse_evaluation_json.total_score
  qualified           string  parse_evaluation_json.qualified
  parse_message       string  parse_8d_json.message
  agent_round_next    string  prepare_revision_brief.agent_round_next
  revision_brief      string  prepare_revision_brief.revision_brief
  revision_targets_json string  prepare_revision_brief.revision_targets_json
  should_continue     string  prepare_revision_brief.should_continue
  previous_report_json string  Loop.previous_report_json（parse 失败时兜底）

出参:
  agent_round         string  下一轮 agent_round
  revision_brief      string  下一轮修订指令
  revision_targets_json string  结构化修订章节键 JSON 数组
  previous_report_json string 本轮 report 供下轮修订
  qualified           string  本轮 qualified
  report_json         string  本轮 report（Loop 出口用）
  evaluation_json     string
  total_score         string
  parse_message       string
"""

from __future__ import annotations


def main(
    report_json: str = "",
    evaluation_json: str = "",
    total_score: str = "0",
    qualified: str = "",
    parse_message: str = "",
    agent_round_next: str = "1",
    revision_brief: str = "",
    revision_targets_json: str = "",
    should_continue: str = "false",
    previous_report_json: str = "",
) -> dict[str, str]:
    rep = (report_json or "").strip() or (previous_report_json or "").strip()
    if should_continue == "true":
        return {
            "agent_round": agent_round_next or "1",
            "revision_brief": revision_brief or "",
            "revision_targets_json": revision_targets_json or "",
            "previous_report_json": rep,
            "qualified": qualified or "不合格",
            "report_json": rep,
            "evaluation_json": evaluation_json or "",
            "total_score": total_score or "0",
            "parse_message": parse_message or "",
        }
    # 最后一轮（合格或达上限）：revision 清空，round 不再递增
    return {
        "agent_round": agent_round_next or "1",
        "revision_brief": "",
        "revision_targets_json": "",
        "previous_report_json": rep,
        "qualified": qualified or "不合格",
        "report_json": rep,
        "evaluation_json": evaluation_json or "",
        "total_score": total_score or "0",
        "parse_message": parse_message or "",
    }
