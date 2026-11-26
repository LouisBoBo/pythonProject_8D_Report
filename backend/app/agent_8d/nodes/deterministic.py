"""确定性代码节点包装 — 调用 dify/code_nodes/*.main。"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.agent_8d.code_nodes_bridge import import_code_nodes
from app.agent_8d.state import Agent8DState

logger = logging.getLogger(__name__)


def _nodes():
    # code_nodes_bridge 按 mtime 自动 reload dify/code_nodes
    return import_code_nodes()


def _fail(step: str, message: str) -> dict[str, Any]:
    return {
        "error": message,
        "round_logs": [{"step": step, "ok": False, "error": message}],
    }


def parse_data_bundle(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    out = _nodes()["parse_data_bundle"].main(
        state.get("bundle_json") or "",
        state.get("part_no") or "",
        state.get("abnormal_reason") or "",
    )
    msg = out.get("message") or ""
    mes_ctx = out.get("mes_context")
    if not mes_ctx:
        return _fail("parse_data_bundle", msg or "parse_data_bundle 失败")
    mes_json = out.get("mes_context_json") or json.dumps(mes_ctx, ensure_ascii=False)
    return {
        "problem_summary": out.get("problem_summary") or "",
        "mes_context": mes_ctx if isinstance(mes_ctx, dict) else {},
        "mes_context_json": mes_json,
        "error": "",
        "round_logs": [
            {
                "step": "parse_data_bundle",
                "ok": True,
                "message": msg,
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }
        ],
    }


def build_d4_context(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    out = _nodes()["build_d4_context"].main(
        state.get("mes_context"),
        state.get("part_no") or "",
        state.get("abnormal_reason") or "",
    )
    msg = out.get("message") or ""
    d4 = out.get("d4_context")
    if not d4:
        return _fail("build_d4_context", msg or "build_d4_context 失败")
    skeleton = d4.get("report_skeleton") if isinstance(d4, dict) else None
    return {
        "d4_context": d4 if isinstance(d4, dict) else {},
        "d4_context_json": out.get("d4_context_json")
        or json.dumps({k: v for k, v in d4.items() if k != "report_skeleton"}, ensure_ascii=False)
        if isinstance(d4, dict)
        else "{}",
        "report_skeleton_json": out.get("report_skeleton_json")
        or json.dumps(skeleton or {}, ensure_ascii=False),
        "agent_round": state.get("agent_round") or "1",
        "revision_brief": state.get("revision_brief") or "",
        "revision_targets_json": state.get("revision_targets_json") or "[]",
        "previous_report_json": state.get("previous_report_json") or "",
        "qualified": "",
        "report_json": "",
        "evaluation_json": "",
        "total_score": "0",
        "parse_message": "",
        "should_continue": "false",
        "error": "",
        "round_logs": [
            {
                "step": "build_d4_context",
                "ok": True,
                "message": msg,
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }
        ],
    }


def compose_prompt(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    out = _nodes()["compose_llm_prompt"].main(
        agent_round=state.get("agent_round") or "1",
        revision_brief=state.get("revision_brief") or "",
        revision_targets_json=state.get("revision_targets_json") or "",
        part_no=state.get("part_no") or "",
        abnormal_reason=state.get("abnormal_reason") or "",
        max_agent_rounds=state.get("max_agent_rounds") or "5",
        mes_context_json=state.get("mes_context_json") or "{}",
        d4_context_json=state.get("d4_context_json") or "{}",
        report_skeleton_json=state.get("report_skeleton_json") or "{}",
        previous_report_json=state.get("previous_report_json") or "",
    )
    msg = out.get("message") or ""
    prompt = out.get("llm_user_prompt") or ""
    if msg != "成功" or not prompt:
        return _fail("compose_llm_prompt", msg or "compose 失败")
    return {
        "llm_user_prompt": prompt,
        "error": "",
        "round_logs": [
            {
                "step": "compose_llm_prompt",
                "ok": True,
                "agent_round": state.get("agent_round") or "1",
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }
        ],
    }


def parse_8d(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    try:
        out = _nodes()["parse_8d_json"].main(
            llm_output=state.get("llm_raw_output") or "",
            action="generate_all",
            section="",
            mes_context=state.get("mes_context"),
            d4_context=state.get("d4_context"),
            agent_round=state.get("agent_round") or "1",
            previous_report_json=state.get("previous_report_json") or "",
            revision_brief=state.get("revision_brief") or "",
        )
    except Exception as exc:
        logger.exception("parse_8d_json crashed; keep previous/empty report")
        prev = (state.get("previous_report_json") or "").strip()
        return {
            "report_json": prev,
            "parse_message": f"解析异常: {exc}",
            "round_logs": [
                {
                    "step": "parse_8d_json",
                    "ok": False,
                    "message": f"解析异常: {exc}",
                    "agent_round": state.get("agent_round") or "1",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }
    return {
        "report_json": out.get("report_json") or "",
        "parse_message": out.get("message") or "",
        "round_logs": [
            {
                "step": "parse_8d_json",
                "ok": (out.get("message") or "") == "成功",
                "message": out.get("message") or "",
                "agent_round": state.get("agent_round") or "1",
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }
        ],
    }


def parse_evaluation(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    out = _nodes()["parse_evaluation_json"].main(
        state.get("eval_raw_output") or "",
        state.get("report_json") or "",
    )
    msg = out.get("message") or ""
    ok = msg == "成功"
    # 本轮评估 JSON 损坏时保留上一轮分数，避免把已有 70+ 分抹成 0 后直接 finalize
    if not ok:
        prev_eval = (state.get("evaluation_json") or "").strip()
        prev_score = str(state.get("total_score") or "0")
        try:
            prev_ok = prev_eval and float(prev_score) > 0
        except (TypeError, ValueError):
            prev_ok = False
        if prev_ok:
            return {
                "evaluation_json": prev_eval,
                "total_score": prev_score,
                "qualified": state.get("qualified") or "不合格",
                "round_logs": [
                    {
                        "step": "parse_evaluation_json",
                        "ok": False,
                        "kept_previous": True,
                        "message": f"本轮评估解析失败，已保留上轮 {prev_score} 分：{msg}",
                        "total_score": prev_score,
                        "qualified": state.get("qualified") or "不合格",
                        "agent_round": state.get("agent_round") or "1",
                        "elapsed_s": round(time.perf_counter() - t0, 2),
                    }
                ],
            }
    return {
        "evaluation_json": out.get("evaluation_json") or "",
        "total_score": out.get("total_score") or "0",
        "qualified": out.get("qualified") or "不合格",
        "round_logs": [
            {
                "step": "parse_evaluation_json",
                "ok": ok,
                "message": msg,
                "total_score": out.get("total_score") or "0",
                "qualified": out.get("qualified") or "",
                "agent_round": state.get("agent_round") or "1",
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }
        ],
    }


def prepare_revision(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    out = _nodes()["prepare_revision_brief"].main(
        evaluation_json=state.get("evaluation_json") or "",
        total_score=state.get("total_score") or "0",
        qualified=state.get("qualified") or "",
        agent_round=state.get("agent_round") or "1",
        max_agent_rounds=state.get("max_agent_rounds") or "5",
        previous_report_json=state.get("report_json") or state.get("previous_report_json") or "",
        parse_message=state.get("parse_message") or "",
    )
    return {
        "revision_brief": out.get("revision_brief") or "",
        "revision_targets_json": out.get("revision_targets_json") or "[]",
        "should_continue": out.get("should_continue") or "false",
        "agent_round_next": out.get("agent_round_next") or state.get("agent_round") or "1",
        "round_logs": [
            {
                "step": "prepare_revision_brief",
                "ok": True,
                "should_continue": out.get("should_continue") or "false",
                "message": out.get("message") or "",
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }
        ],
    }


def update_loop_state(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    out = _nodes()["agent_update_loop_state"].main(
        report_json=state.get("report_json") or "",
        evaluation_json=state.get("evaluation_json") or "",
        total_score=state.get("total_score") or "0",
        qualified=state.get("qualified") or "",
        parse_message=state.get("parse_message") or "",
        agent_round_next=state.get("agent_round_next") or "1",
        revision_brief=state.get("revision_brief") or "",
        revision_targets_json=state.get("revision_targets_json") or "[]",
        should_continue=state.get("should_continue") or "false",
        previous_report_json=state.get("previous_report_json") or "",
    )
    cur_rep = (out.get("report_json") or "").strip()
    cur_score_s = out.get("total_score") or "0"
    try:
        cur_score = float(cur_score_s)
    except (TypeError, ValueError):
        cur_score = 0.0
    try:
        best_score = float(state.get("best_total_score") or 0)
    except (TypeError, ValueError):
        best_score = 0.0
    if cur_rep and cur_score >= best_score:
        best_score_s = cur_score_s
        best_rep = cur_rep
        best_eval = out.get("evaluation_json") or ""
        best_qual = out.get("qualified") or ""
    else:
        best_score_s = state.get("best_total_score") or cur_score_s
        best_rep = state.get("best_report_json") or cur_rep
        best_eval = state.get("best_evaluation_json") or (out.get("evaluation_json") or "")
        best_qual = state.get("best_qualified") or (out.get("qualified") or "")
    return {
        "agent_round": out.get("agent_round") or "1",
        "revision_brief": out.get("revision_brief") or "",
        "revision_targets_json": out.get("revision_targets_json") or "[]",
        "previous_report_json": out.get("previous_report_json") or "",
        "qualified": out.get("qualified") or "",
        "report_json": out.get("report_json") or "",
        "evaluation_json": out.get("evaluation_json") or "",
        "total_score": out.get("total_score") or "0",
        "parse_message": out.get("parse_message") or "",
        "best_total_score": best_score_s,
        "best_report_json": best_rep,
        "best_evaluation_json": best_eval,
        "best_qualified": best_qual,
        "round_logs": [
            {
                "step": "agent_update_loop_state",
                "ok": True,
                "qualified": out.get("qualified") or "",
                "should_continue": state.get("should_continue") or "false",
                "next_round": out.get("agent_round") or "",
                "best_total_score": best_score_s,
            }
        ],
    }


def finalize(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {
            "final_report_json": "",
            "final_message": state.get("error") or "失败",
            "qualified": "不合格",
            "agent_iterations": state.get("agent_round") or "0",
        }
    out = _nodes()["finalize_agent_output"].main(
        qualified=state.get("qualified") or "",
        report_json=state.get("report_json") or "",
        total_score=state.get("total_score") or "0",
        evaluation_json=state.get("evaluation_json") or "",
        parse_message=state.get("parse_message") or "",
        agent_round=state.get("agent_round") or "1",
        max_agent_rounds=state.get("max_agent_rounds") or "5",
    )
    return {
        "final_report_json": out.get("report_json") or "",
        "final_message": out.get("message") or "",
        "evaluation_json": out.get("evaluation_json") or state.get("evaluation_json") or "",
        "total_score": out.get("total_score") or state.get("total_score") or "0",
        "qualified": out.get("qualified") or "",
        "evaluation_message": out.get("evaluation_message") or "",
        "agent_iterations": out.get("agent_iterations") or "1",
        "round_logs": [
            {
                "step": "finalize_agent_output",
                "ok": out.get("qualified") == "合格",
                "message": out.get("message") or "",
                "qualified": out.get("qualified") or "",
                "total_score": out.get("total_score") or "",
            }
        ],
    }


def route_after_update(state: Agent8DState) -> str:
    if state.get("error"):
        return "finalize"
    if (state.get("should_continue") or "").lower() == "true":
        return "compose"
    return "finalize"


def route_after_mes(state: Agent8DState) -> str:
    return "finalize" if state.get("error") else "parse_data_bundle"


def route_after_parse_bundle(state: Agent8DState) -> str:
    return "finalize" if state.get("error") else "enrich_fmea_graph"


def route_after_d4(state: Agent8DState) -> str:
    return "finalize" if state.get("error") else "compose"


def route_after_compose(state: Agent8DState) -> str:
    return "finalize" if state.get("error") else "writer"
