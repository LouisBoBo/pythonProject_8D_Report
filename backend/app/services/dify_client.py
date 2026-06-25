from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from app.config import get_settings
from app.schemas.mes import MesContext
from app.schemas.report import ReportContent
from app.services.mes_adapter import mes_adapter

logger = logging.getLogger(__name__)
settings = get_settings()

SECTION_KEYS = {
    "d1": "d1_team",
    "d2": "d2_problem",
    "d3": "d3_containment",
    "d4": "d4_root_cause",
    "d5": "d5_corrective",
    "d6": "d6_verification",
    "d7": "d7_prevention",
    "d8": "d8_closure",
}


class DifyClientError(Exception):
    pass


class DifyClient:
    def __init__(self) -> None:
        self.base_url = settings.dify_base_url.rstrip("/")
        self.api_key = settings.dify_8d_api_key
        self.timeout = settings.dify_timeout_seconds
        self.max_retries = settings.dify_max_retries

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if "ngrok" in self.base_url:
            headers["ngrok-skip-browser-warning"] = "true"
        return headers

    async def run_workflow(
        self,
        action: str,
        mes_context: MesContext,
        current_report: ReportContent,
        user_notes: str = "",
        section: str | None = None,
        user: str = "report-api",
    ) -> dict[str, Any]:
        if not self.api_key:
            return self._mock_generate(action, mes_context, current_report, section)

        payload = {
            "inputs": {
                "part_no": mes_context.part_no or "",
                "abnormal_reason": mes_context.abnormal_reason or mes_context.problem_desc or "",
                "mes_context": json.dumps(
                    {
                        **mes_context.model_dump(),
                        "_action": action,
                        "_section": section or "",
                        "_user_notes": user_notes,
                        "_current_report": current_report.model_dump(mode="json"),
                    },
                    ensure_ascii=False,
                ),
            },
            "response_mode": "blocking",
            "user": user,
        }

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(
                        f"{self.base_url}/workflows/run",
                        headers=self._headers(),
                        json=payload,
                    )
                if resp.status_code >= 400:
                    raise DifyClientError(f"Dify HTTP {resp.status_code}: {resp.text}")
                data = resp.json()
                outputs = data.get("data", {}).get("outputs", {})
                if not outputs:
                    raise DifyClientError("Dify 返回无 outputs")
                msg = outputs.get("message", "")
                if msg and msg != "成功":
                    raise DifyClientError(msg)
                report_json = outputs.get("report_json")
                if isinstance(report_json, str):
                    return json.loads(report_json)
                if isinstance(report_json, dict):
                    return report_json
                raise DifyClientError("report_json 格式无效")
            except Exception as exc:
                last_error = exc
                logger.warning("Dify call attempt %s failed: %s", attempt + 1, exc)
        raise DifyClientError(str(last_error))

    def _mock_generate(
        self,
        action: str,
        mes_context: MesContext,
        current_report: ReportContent,
        section: str | None,
    ) -> dict[str, Any]:
        d1_content = current_report.d1_team.content
        if not d1_content and mes_context.part_no:
            d1_content = mes_adapter.fetch_d1_team(mes_context.part_no).content
        generated = {
            "d1_team": {"content": d1_content or ""},
            "d2_problem": {
                "product": f"料号：{mes_context.part_no}",
                "phenomenon": (
                    f"报废率{mes_context.defect_rate or '0.00%'}，"
                    f"主要不良项目：{mes_context.abnormal_reason or mes_context.problem_desc or '待确认'}"
                ),
                "discovery_process": mes_context.occurrence_process or "成型检验",
                "affected_qty": mes_context.defect_quantity or "见追溯报告",
            },
            "d3_containment": {
                "title": "紧急遏制措施（24h内执行）",
                "items": [
                    "立即对库存相关批次100%检验，隔离可疑品",
                    "问题工序增加自检频率至每2小时一次",
                    "通知相关客户并评估对外影响",
                ],
            },
            "d4_root_cause": {
                "defect_phenomenon": mes_context.abnormal_reason or mes_context.problem_desc or "待确认",
                "why_chain": [
                    {"why": "什么导致了该不良?", "answer": "需进一步分析原因"},
                    {"why": "为什么出现该工艺偏差?", "answer": "待现场确认设备参数与来料状态"},
                    {"why": "为什么未被及时发现?", "answer": "检验频次与抽样方案需复核"},
                ],
            },
            "d5_corrective": {
                "items": [
                    "建议专项排查处理",
                    "调整油墨粘度至规范值",
                    "加强前处理磨板工序",
                ],
            },
            "d6_verification": {
                "criteria": [
                    "报废率降低 ≥ 50%",
                    "无同类客户投诉",
                    "工序良率恢复至目标值",
                ],
            },
            "d7_prevention": {
                "items": [
                    "更新《作业指导书》，增加关键工序管控要点",
                    "将本案例纳入品质知识库",
                    "同类产品、同类工序开展预防性排查",
                ],
            },
            "d8_closure": {
                "confirmations": [
                    "问题已按计划关闭",
                    "改善效果已验证",
                    "知识已固化入系统",
                ],
            },
        }

        if action == "regenerate_section" and section:
            key = SECTION_KEYS.get(section)
            if key:
                return {key: generated[key]}
        return generated

    def merge_generated(
        self,
        current: ReportContent,
        generated: dict[str, Any],
    ) -> ReportContent:
        data = current.model_dump()
        for key, value in generated.items():
            if key in data and isinstance(value, dict):
                data[key] = {**data[key], **value}
            elif key in data:
                data[key] = value
        return ReportContent.model_validate(data)


dify_client = DifyClient()
