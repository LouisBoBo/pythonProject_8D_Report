"""知识图谱 enrichment 节点 — 在 build_d4 前注入 FMEA Graph。"""

from __future__ import annotations

import logging
import time
from typing import Any

from app.agent_8d.state import Agent8DState
from app.services.fmea_graph_client import enrich_mes_context_with_fmea_graph

logger = logging.getLogger(__name__)


def enrich_fmea_graph(state: Agent8DState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    t0 = time.perf_counter()
    mes = state.get("mes_context") if isinstance(state.get("mes_context"), dict) else {}
    if not mes:
        return {
            "round_logs": [
                {"step": "enrich_fmea_graph", "ok": False, "error": "mes_context 为空"}
            ]
        }
    try:
        enriched = enrich_mes_context_with_fmea_graph(mes)
        kg = enriched.get("fmea_graph") if isinstance(enriched.get("fmea_graph"), dict) else {}
        import json

        matched = bool(kg.get("matched"))
        if not matched:
            logger.warning(
                "FMEA 图谱未命中 part 异常=%s err=%s",
                (mes.get("abnormal_reason") or mes.get("problem_desc") or "")[:80],
                kg.get("error") or "",
            )
        return {
            "mes_context": enriched,
            "mes_context_json": json.dumps(enriched, ensure_ascii=False),
            "round_logs": [
                {
                    "step": "enrich_fmea_graph",
                    "ok": True,
                    "matched": matched,
                    "matched_name": kg.get("matched_name") or "",
                    "score": kg.get("score"),
                    "root_cause_n": len(kg.get("root_causes") or []) if matched else 0,
                    "error": kg.get("error") or "",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ],
        }
    except Exception as exc:
        logger.exception("enrich_fmea_graph failed")
        return {
            "round_logs": [
                {
                    "step": "enrich_fmea_graph",
                    "ok": False,
                    "error": str(exc),
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }
            ]
        }
