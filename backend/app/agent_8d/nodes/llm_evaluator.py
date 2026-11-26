"""DeepAgent Evaluator — 专业八维评分 JSON。"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from langchain_core.tools import tool

from app.agent_8d.nodes.llm_common import invoke_deep_agent, llm_configured
from app.agent_8d.nodes.stub_llm import stub_evaluator_output
from app.agent_8d.prompts import load_system_evaluate_8d
from app.agent_8d.state import Agent8DState
from app.config import get_settings

logger = logging.getLogger(__name__)


def evaluator_node(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    report_json = state.get("report_json") or ""
    mes_ctx = state.get("mes_context") if isinstance(state.get("mes_context"), dict) else {}
    mes_json = state.get("mes_context_json") or "{}"

    if not report_json:
        raw = stub_evaluator_output("{}", mes_ctx)
        return {
            "eval_raw_output": raw,
            "round_logs": [
                {
                    "step": "evaluator",
                    "ok": False,
                    "mode": "empty_report",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }

    if not llm_configured():
        raw = stub_evaluator_output(report_json, mes_ctx)
        return {
            "eval_raw_output": raw,
            "round_logs": [
                {
                    "step": "evaluator",
                    "ok": True,
                    "mode": "stub",
                    "agent_round": state.get("agent_round") or "1",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }

    fmea_pack = mes_ctx.get("fmea_graph") if isinstance(mes_ctx.get("fmea_graph"), dict) else {}
    fmea_json = json.dumps(fmea_pack or {}, ensure_ascii=False)

    @tool
    def read_report_json() -> str:
        """只读：本轮定稿 report_json。"""
        return report_json

    @tool
    def read_mes_context() -> str:
        """只读：MES/ERP 业务事实，用于交叉校验 D1–D3。"""
        return mes_json

    @tool
    def read_fmea_graph() -> str:
        """只读：缺陷知识图谱命中；matched=true 时须检查 D4 是否引用图谱根因。"""
        return fmea_json

    user_prompt = (
        "请对下列 8D 报告做专业评审，只输出评估 JSON。\n"
        "可用工具读取 report_json、mes_context、fmea_graph。\n"
        "校验：业务事实对齐 MES；若图谱已命中，D4 根因须与图谱一致并有 [图谱:…] 证据。\n"
        f"料号：{state.get('part_no') or ''}\n"
        f"异常说明：{state.get('abnormal_reason') or ''}\n"
        f"图谱命中：{bool(fmea_pack.get('matched'))} "
        f"缺陷名={fmea_pack.get('matched_name') or '—'}\n"
    )
    settings = get_settings()
    try:
        raw = invoke_deep_agent(
            system_prompt=load_system_evaluate_8d(),
            user_prompt=user_prompt,
            tools=[read_report_json, read_mes_context, read_fmea_graph],
            model_name=settings.llm_model_evaluator,
            name="8d-evaluator",
        )
        if not raw:
            raise RuntimeError("Evaluator 返回空内容")
        return {
            "eval_raw_output": raw,
            "round_logs": [
                {
                    "step": "evaluator",
                    "ok": True,
                    "mode": "deepagents",
                    "agent_round": state.get("agent_round") or "1",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }
    except Exception as exc:
        logger.exception("evaluator deep agent failed")
        return {
            "error": f"Evaluator 失败: {exc}",
            "eval_raw_output": "",
            "round_logs": [
                {
                    "step": "evaluator",
                    "ok": False,
                    "error": str(exc),
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }
