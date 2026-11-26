"""MES 取数节点 — 仅走 mes_adapter（与 Web/脚本一致）。"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.agent_8d.state import Agent8DState
from app.services.mes_adapter import mes_adapter

logger = logging.getLogger(__name__)


def fetch_mes(state: Agent8DState) -> dict[str, Any]:
    part_no = (state.get("part_no") or "").strip()
    abnormal_reason = (state.get("abnormal_reason") or "").strip()
    t0 = time.perf_counter()
    if not part_no:
        return {"error": "请填写料号", "round_logs": [{"step": "fetch_mes", "ok": False, "error": "空料号"}]}
    if not abnormal_reason:
        return {
            "error": "请填写异常说明",
            "round_logs": [{"step": "fetch_mes", "ok": False, "error": "空异常说明"}],
        }
    try:
        bundle = mes_adapter.fetch_part_data_bundle(part_no, abnormal_reason)
        payload = bundle.model_dump(mode="json") if hasattr(bundle, "model_dump") else dict(bundle)
        elapsed = round(time.perf_counter() - t0, 2)
        logger.info("fetch_mes ok part_no=%s elapsed=%ss", part_no, elapsed)
        return {
            "bundle_json": json.dumps(payload, ensure_ascii=False),
            "error": "",
            "round_logs": [{"step": "fetch_mes", "ok": True, "elapsed_s": elapsed}],
        }
    except Exception as exc:
        logger.exception("fetch_mes failed")
        return {
            "error": f"MES 取数失败: {exc}",
            "round_logs": [{"step": "fetch_mes", "ok": False, "error": str(exc)}],
        }
