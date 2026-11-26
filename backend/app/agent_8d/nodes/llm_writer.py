"""DeepAgent Writer — 生成 D4–D8 JSON（约束型）。"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from langchain_core.tools import tool

from app.agent_8d.nodes.llm_common import invoke_deep_agent, llm_configured
from app.agent_8d.nodes.stub_llm import stub_writer_output
from app.agent_8d.prompts import load_system_pcb_8d
from app.agent_8d.state import Agent8DState
from app.config import get_settings

logger = logging.getLogger(__name__)


def writer_node(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    mes_ctx = state.get("mes_context") if isinstance(state.get("mes_context"), dict) else {}
    d4_ctx = state.get("d4_context") if isinstance(state.get("d4_context"), dict) else {}
    prompt = state.get("llm_user_prompt") or ""

    if not llm_configured():
        raw = stub_writer_output(mes_ctx, d4_ctx)
        return {
            "llm_raw_output": raw,
            "round_logs": [
                {
                    "step": "writer",
                    "ok": True,
                    "mode": "stub",
                    "agent_round": state.get("agent_round") or "1",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }

    mes_json = state.get("mes_context_json") or "{}"
    d4_json = state.get("d4_context_json") or "{}"
    skeleton = state.get("report_skeleton_json") or "{}"
    brief = state.get("revision_brief") or ""
    fmea_pack = mes_ctx.get("fmea_graph") if isinstance(mes_ctx.get("fmea_graph"), dict) else {}
    if not fmea_pack and isinstance(d4_ctx.get("fmea_graph"), dict):
        fmea_pack = d4_ctx.get("fmea_graph") or {}
    fmea_json = json.dumps(fmea_pack or {}, ensure_ascii=False)

    @tool
    def read_mes_context() -> str:
        """只读：MES/ERP 业务事实（D1–D3、客户、料号、工序、数量、WIP）。"""
        return mes_json

    @tool
    def read_fmea_graph() -> str:
        """只读：缺陷知识图谱命中结果（根因 root_causes、对策 countermeasures）。D4/D5 须优先引用。"""
        return fmea_json

    @tool
    def read_d4_brief() -> str:
        """只读：D4 brief（已注入图谱 why_seed / fmea_d5_items）。"""
        return d4_json

    @tool
    def read_skeleton() -> str:
        """只读：返回 report_skeleton_json。"""
        return skeleton

    @tool
    def read_revision_brief() -> str:
        """只读：返回本轮 revision_brief（第 1 轮可为空）。"""
        return brief or "（本轮无修订指令）"

    settings = get_settings()
    try:
        raw = invoke_deep_agent(
            system_prompt=load_system_pcb_8d(),
            user_prompt=prompt,
            tools=[
                read_mes_context,
                read_fmea_graph,
                read_d4_brief,
                read_skeleton,
                read_revision_brief,
            ],
            model_name=settings.llm_model_writer,
            name="8d-writer",
        )
        if not raw:
            raise RuntimeError("Writer 返回空内容")
        return {
            "llm_raw_output": raw,
            "round_logs": [
                {
                    "step": "writer",
                    "ok": True,
                    "mode": "deepagents",
                    "agent_round": state.get("agent_round") or "1",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }
    except Exception as exc:
        logger.exception("writer deep agent failed")
        return {
            "error": f"Writer 失败: {exc}",
            "llm_raw_output": "",
            "round_logs": [
                {
                    "step": "writer",
                    "ok": False,
                    "error": str(exc),
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }
