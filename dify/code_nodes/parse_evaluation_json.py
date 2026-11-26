"""Dify 代码节点 — 解析 LLM 8D 专业评估 JSON，加权计分并判定合格线。

入参:
  llm_output      string  LLM 评估节点 text
  report_json     string  parse_8d_json.report_json（可选，用于交叉校验章节存在）

出参:
  evaluation_json   string  完整评估结果（含复算总分）
  total_score       string  加权总分（0–100，保留 1 位小数）
  qualified         string  合格 | 不合格
  message           string  成功 | 失败原因
"""

from __future__ import annotations

import json
import re
from typing import Any

PASS_THRESHOLD = 85.0

SECTION_WEIGHTS: dict[str, int] = {
    "d1_team": 5,
    "d2_problem": 8,
    "d3_containment": 10,
    "d4_root_cause": 25,
    "d5_corrective": 20,
    "d6_verification": 15,
    "d7_prevention": 10,
    "d8_closure": 7,
}

DIMENSION_KEYS: tuple[str, ...] = (
    "safety",
    "reliability",
    "feasibility",
    "usability",
    "confidence",
    "stakeholder_acceptance",
    "completeness",
    "logical_consistency",
)

DIMENSION_LABELS: dict[str, str] = {
    "safety": "安全性",
    "reliability": "可靠性",
    "feasibility": "可行性",
    "usability": "可用性",
    "confidence": "置信度",
    "stakeholder_acceptance": "多方认可",
    "completeness": "完整性",
    "logical_consistency": "逻辑一致性",
}

CROSS_CUTTING_KEYS: tuple[str, ...] = (
    "d4_to_d8_chain",
    "mes_traceability",
    "pcb_industry_fit",
)


def _repair_json_text(raw: str) -> str:
    s = (raw or "").lstrip("\ufeff").strip()
    s = (
        s.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
    for _ in range(8):
        nxt = re.sub(r",(\s*[}\]])", r"\1", s)
        if nxt == s:
            break
        s = nxt
    return s


def _extract_json(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("LLM 输出为空")
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("未找到 JSON 对象")
    chunk = raw[start : end + 1]
    last_err: Exception | None = None
    for variant in (chunk, _repair_json_text(chunk)):
        try:
            data = json.loads(variant)
        except json.JSONDecodeError as exc:
            last_err = exc
            continue
        if isinstance(data, dict):
            return data
        last_err = ValueError("根节点必须是 JSON 对象")
    if last_err:
        raise last_err
    raise ValueError("未找到 JSON 对象")


def _clamp_score(value: Any) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(10.0, num))


def _section_raw_score(dimensions: dict[str, Any]) -> float:
    if not dimensions:
        return 0.0
    scores = [_clamp_score(dimensions.get(k)) for k in DIMENSION_KEYS]
    return round(sum(scores) / len(DIMENSION_KEYS) * 10, 1)


def _compute_weighted_total(section_results: dict[str, Any]) -> float:
    total = 0.0
    for key, weight in SECTION_WEIGHTS.items():
        sec = section_results.get(key, {})
        raw = sec.get("raw_score", 0.0)
        total += raw * weight / 100.0
    return round(total, 1)


def _normalize_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return []


def _build_section(key: str, src: Any) -> dict[str, Any]:
    weight = SECTION_WEIGHTS[key]
    block = src if isinstance(src, dict) else {}
    dims_in = block.get("dimensions") if isinstance(block.get("dimensions"), dict) else {}
    dimensions: dict[str, float] = {}
    for dk in DIMENSION_KEYS:
        dimensions[dk] = round(_clamp_score(dims_in.get(dk)), 1)
    raw = _section_raw_score(dimensions)
    weighted = round(raw * weight / 100.0, 2)
    return {
        "section_key": key,
        "weight": weight,
        "dimensions": dimensions,
        "dimension_labels": DIMENSION_LABELS,
        "raw_score": raw,
        "weighted_contribution": weighted,
        "highlights": _normalize_list(block.get("highlights")),
        "issues": _normalize_list(block.get("issues")),
        "suggestions": _normalize_list(block.get("suggestions")),
    }


def _fail(msg: str) -> dict[str, str]:
    return {
        "evaluation_json": "",
        "total_score": "0",
        "qualified": "不合格",
        "message": msg,
    }


def _ok(payload: dict[str, Any]) -> dict[str, str]:
    total = payload["overall"]["total_score"]
    qualified = payload["overall"]["qualified"]
    return {
        "evaluation_json": json.dumps(payload, ensure_ascii=False, indent=2),
        "total_score": str(total),
        "qualified": qualified,
        "message": "成功",
    }


def _grade_label(score: float) -> str:
    if score >= 95:
        return "卓越"
    if score >= 85:
        return "合格"
    if score >= 70:
        return "待改进"
    return "不合格"


def main(llm_output: str, report_json: str = "") -> dict[str, str]:
    if not (report_json or "").strip():
        return _fail("report_json 为空，无法评估（parse 节点可能失败，请检查 parse.message）")

    try:
        data = _extract_json(llm_output)
    except (json.JSONDecodeError, ValueError) as exc:
        return _fail(f"评估 JSON 解析失败: {exc}")

    sections_in = data.get("sections")
    if not isinstance(sections_in, dict):
        return _fail("缺少 sections 对象")

    section_results: dict[str, Any] = {}
    for key in SECTION_WEIGHTS:
        section_results[key] = _build_section(key, sections_in.get(key))

    total_score = _compute_weighted_total(section_results)
    qualified = "合格" if total_score >= PASS_THRESHOLD else "不合格"

    cross_in = data.get("cross_cutting") if isinstance(data.get("cross_cutting"), dict) else {}
    cross_cutting: dict[str, Any] = {"notes": str(cross_in.get("notes") or "").strip()}
    cross_scores: list[float] = []
    for ck in CROSS_CUTTING_KEYS:
        score = round(_clamp_score(cross_in.get(ck)), 1)
        cross_cutting[ck] = score
        cross_scores.append(score)
    cross_cutting["average"] = round(sum(cross_scores) / len(cross_scores), 1) if cross_scores else 0.0

    summary_in = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    llm_verdict = str(summary_in.get("verdict") or "").strip()

    summary = {
        "verdict": qualified,
        "llm_verdict": llm_verdict,
        "verdict_mismatch": llm_verdict == "合格" and qualified != "合格",
        "executive_summary": str(summary_in.get("executive_summary") or "").strip(),
        "critical_gaps": _normalize_list(summary_in.get("critical_gaps")),
        "priority_actions": _normalize_list(summary_in.get("priority_actions")),
    }

    dimension_averages: dict[str, float] = {}
    for dk in DIMENSION_KEYS:
        vals = [section_results[k]["dimensions"][dk] for k in SECTION_WEIGHTS]
        dimension_averages[dk] = round(sum(vals) / len(vals), 1)

    payload: dict[str, Any] = {
        "pass_threshold": PASS_THRESHOLD,
        "section_weights": SECTION_WEIGHTS,
        "sections": section_results,
        "dimension_averages": dimension_averages,
        "dimension_labels": DIMENSION_LABELS,
        "cross_cutting": cross_cutting,
        "summary": summary,
        "overall": {
            "total_score": total_score,
            "qualified": qualified,
            "grade": _grade_label(total_score),
        },
    }

    if report_json:
        try:
            report = json.loads(report_json) if isinstance(report_json, str) else report_json
            if isinstance(report, dict):
                missing = [k for k in SECTION_WEIGHTS if k not in report]
                if missing:
                    payload["report_integrity_warning"] = f"报告缺少章节: {', '.join(missing)}"
        except json.JSONDecodeError:
            payload["report_integrity_warning"] = "report_json 无法解析，未做完整性校验"

    return _ok(payload)
