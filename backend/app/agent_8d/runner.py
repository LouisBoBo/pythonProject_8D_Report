"""对外入口：run_8d → finalize 同构出参。"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.agent_8d.graph import get_compiled_graph
from app.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class Agent8DResult:
    ok: bool
    qualified: str
    report_json: str
    report: dict[str, Any]
    message: str
    total_score: str
    evaluation_json: str
    agent_iterations: str
    evaluation_message: str
    round_logs: list[dict[str, Any]] = field(default_factory=list)
    thread_id: str = ""
    elapsed_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "qualified": self.qualified,
            "report_json": self.report_json,
            "report": self.report,
            "message": self.message,
            "total_score": self.total_score,
            "evaluation_json": self.evaluation_json,
            "agent_iterations": self.agent_iterations,
            "evaluation_message": self.evaluation_message,
            "round_logs": self.round_logs,
            "thread_id": self.thread_id,
            "elapsed_s": self.elapsed_s,
        }


def run_8d(
    part_no: str,
    abnormal_reason: str,
    *,
    max_agent_rounds: int | None = None,
    thread_id: str | None = None,
) -> Agent8DResult:
    settings = get_settings()
    rounds = max_agent_rounds if max_agent_rounds is not None else settings.max_agent_rounds
    tid = thread_id or f"8d-{uuid.uuid4().hex[:12]}"
    t0 = time.perf_counter()

    graph = get_compiled_graph()
    initial = {
        "part_no": (part_no or "").strip(),
        "abnormal_reason": (abnormal_reason or "").strip(),
        "max_agent_rounds": str(max(1, int(rounds))),
        "thread_id": tid,
        "agent_round": "1",
        "revision_brief": "",
        "revision_targets_json": "[]",
        "previous_report_json": "",
        "round_logs": [],
        "error": "",
    }
    config = {"configurable": {"thread_id": tid}}
    try:
        final = graph.invoke(initial, config=config)
    except Exception as exc:
        logger.exception("run_8d graph failed thread=%s", tid)
        return Agent8DResult(
            ok=False,
            qualified="不合格",
            report_json="",
            report={},
            message=f"LangGraph 执行失败: {exc}",
            total_score="0",
            evaluation_json="",
            agent_iterations="0",
            evaluation_message=str(exc),
            round_logs=[],
            thread_id=tid,
            elapsed_s=round(time.perf_counter() - t0, 2),
        )

    # finalize 仅合格时写 final_report_json；否则取 loop 稿或跨轮最优稿
    report_json = (final.get("final_report_json") or final.get("report_json") or "").strip()
    total_score = str(final.get("total_score") or "0")
    evaluation_json = final.get("evaluation_json") or ""
    qualified = final.get("qualified") or "不合格"
    message = final.get("final_message") or final.get("error") or ""

    def _f(v: Any) -> float:
        try:
            return float(v or 0)
        except (TypeError, ValueError):
            return 0.0

    best_rep = (final.get("best_report_json") or "").strip()
    best_score = _f(final.get("best_total_score"))
    if best_rep and (not report_json or best_score >= _f(total_score)):
        report_json = best_rep
        total_score = str(final.get("best_total_score") or total_score)
        evaluation_json = final.get("best_evaluation_json") or evaluation_json
        if final.get("best_qualified"):
            qualified = str(final.get("best_qualified"))

    report: dict[str, Any] = {}
    if report_json:
        try:
            parsed = json.loads(report_json)
            if isinstance(parsed, dict):
                report = parsed
        except json.JSONDecodeError:
            message = message or "report_json 无法解析"
            report_json = ""
            report = {}
            if qualified == "合格":
                qualified = "不合格"

    ok = qualified == "合格" and bool(report)
    if (not ok) and report and _f(total_score) > 0:
        # 有完整草稿时明确告知可预览/落库，避免「报告不予输出」造成空结果体验
        message = (
            f"未达合格线 85（最优 {total_score} 分），已保留完整草稿供预览与人工修订"
        )
    elapsed = round(time.perf_counter() - t0, 2)
    logger.info(
        "run_8d done thread=%s qualified=%s score=%s rounds=%s elapsed=%ss draft=%s",
        tid,
        qualified,
        total_score,
        final.get("agent_iterations"),
        elapsed,
        bool(report),
    )
    return Agent8DResult(
        ok=ok,
        qualified=qualified,
        report_json=report_json if report else "",
        report=report,
        message=message or ("成功" if ok else "未合格"),
        total_score=total_score,
        evaluation_json=evaluation_json,
        agent_iterations=str(final.get("agent_iterations") or "1"),
        evaluation_message=final.get("evaluation_message") or "",
        round_logs=list(final.get("round_logs") or []),
        thread_id=tid,
        elapsed_s=elapsed,
    )
