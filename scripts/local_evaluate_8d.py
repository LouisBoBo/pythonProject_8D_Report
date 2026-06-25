"""本地结构评分 — 测试环境无 Dify/LLM 评估时，对定稿 report_json 做规则化打分。

权重与合格线与 parse_evaluation_json.py 一致（≥85 合格），分数为结构/一致性启发式，非 LLM 专业评审。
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


def _clamp(n: float, lo: float = 0.0, hi: float = 10.0) -> float:
    return max(lo, min(hi, n))


def _s(text: Any) -> str:
    return str(text or "").strip()


def _list_items(obj: Any, key: str) -> list[Any]:
    if not isinstance(obj, dict):
        return []
    val = obj.get(key)
    return val if isinstance(val, list) else []


def _avg(dims: dict[str, float]) -> float:
    if not dims:
        return 0.0
    return round(sum(dims.values()) / len(dims) * 10, 1)


def _score_d1(d1: dict[str, Any]) -> tuple[float, dict[str, float]]:
    members = _list_items(d1, "members")
    dims = {
        "completeness": _clamp(10 if len(members) >= 4 else 6 if members else 0),
        "stakeholder_acceptance": _clamp(8 if len(members) >= 6 else 5 if members else 0),
        "usability": _clamp(8 if all(_s(m.get("name")) for m in members if isinstance(m, dict)) else 4),
        "logical_consistency": 7.0,
        "safety": 7.0,
        "reliability": 7.0,
        "feasibility": 7.0,
        "confidence": 6.0,
    }
    return _avg(dims), dims


def _score_d2(d2: dict[str, Any], mes: dict[str, Any]) -> tuple[float, dict[str, float]]:
    mes_d2 = mes.get("d2_problem") if isinstance(mes.get("d2_problem"), dict) else {}
    part_ok = _s(d2.get("part_no")) == _s(mes_d2.get("part_no") or mes.get("part_no"))
    phen = _s(d2.get("phenomenon") or d2.get("defect_desc"))
    dims = {
        "completeness": _clamp(9 if phen and _s(d2.get("process")) else 5 if phen else 2),
        "mes_traceability": _clamp(10 if part_ok else 4),
        "logical_consistency": 8.0,
        "confidence": _clamp(8 if _s(d2.get("defect_qty")) else 5),
        "usability": 7.0,
        "reliability": 7.0,
        "feasibility": 7.0,
        "stakeholder_acceptance": 7.0,
    }
    return _avg(dims), dims


def _score_d3(d3: dict[str, Any]) -> tuple[float, dict[str, float]]:
    items = _list_items(d3, "items")
    with_owner = sum(1 for i in items if isinstance(i, dict) and "责任人" in _s(i.get("action") or i.get("description")))
    dims = {
        "completeness": _clamp(10 if len(items) >= 4 else 7 if len(items) >= 2 else 3),
        "feasibility": _clamp(9 if with_owner >= 2 else 5),
        "safety": _clamp(9 if any("隔离" in _s(i) or "停线" in _s(i) for i in items) else 6),
        "usability": _clamp(8 if with_owner else 4),
        "logical_consistency": 7.0,
        "confidence": 7.0,
        "reliability": 7.0,
        "stakeholder_acceptance": 7.0,
    }
    return _avg(dims), dims


def _score_d4(d4: dict[str, Any], d4_ctx: dict[str, Any]) -> tuple[float, dict[str, float]]:
    chain = _list_items(d4, "why_chain")
    layers = [c for c in chain if isinstance(c, dict) and _s(c.get("answer"))]
    m1e = sum(1 for c in layers if re.match(r"^【[人机料法环]】", _s(c.get("answer"))))
    seed = d4_ctx.get("why_chain_seed") or []
    copied = 0
    for i, c in enumerate(layers[:4]):
        ans = _s(c.get("answer"))
        if i < len(seed) and isinstance(seed[i], dict):
            if ans == _s(seed[i].get("answer")):
                copied += 1
    rule = d4_ctx.get("matched_rule") if isinstance(d4_ctx.get("matched_rule"), dict) else {}
    domain_kw = rule.get("domain_keywords") or []
    blob = " ".join(_s(c.get("answer")) for c in layers)
    domain_hit = any(_s(kw) in blob for kw in domain_kw) if domain_kw else True
    dims = {
        "completeness": _clamp(10 if len(layers) >= 4 else 5 if layers else 0),
        "logical_consistency": _clamp(9 if copied == 0 else 4 if copied >= 2 else 6),
        "reliability": _clamp(9 if domain_hit else 5),
        "confidence": _clamp(8 if m1e >= 3 else 5),
        "usability": _clamp(8 if _s(d4.get("defect_phenomenon")) else 4),
        "feasibility": 7.0,
        "safety": 7.0,
        "stakeholder_acceptance": 7.0,
    }
    return _avg(dims), dims


def _score_d5(d5: dict[str, Any]) -> tuple[float, dict[str, float]]:
    items = [i for i in _list_items(d5, "items") if isinstance(i, dict)]
    linked = sum(1 for i in items if "【D4-L" in _s(i.get("action") or i.get("measure")))
    dims = {
        "completeness": _clamp(10 if len(items) >= 4 else 7 if len(items) >= 3 else 3),
        "logical_consistency": _clamp(10 if linked >= 3 else 6 if linked else 4),
        "feasibility": _clamp(8 if all(_s(i.get("owner")) for i in items) else 5),
        "usability": 7.0,
        "confidence": 7.0,
        "reliability": 7.0,
        "safety": 7.0,
        "stakeholder_acceptance": 7.0,
    }
    return _avg(dims), dims


def _score_d6(d6: dict[str, Any]) -> tuple[float, dict[str, float]]:
    criteria = [c for c in _list_items(d6, "criteria") if isinstance(c, dict)]
    linked = sum(1 for c in criteria if "【验D5" in _s(c.get("criterion") or c.get("method")))
    dims = {
        "completeness": _clamp(10 if len(criteria) >= 4 else 7 if len(criteria) >= 3 else 3),
        "logical_consistency": _clamp(10 if linked >= 2 else 5),
        "reliability": 7.0,
        "feasibility": 7.0,
        "usability": 7.0,
        "confidence": 7.0,
        "safety": 7.0,
        "stakeholder_acceptance": 7.0,
    }
    return _avg(dims), dims


def _score_d7(d7: dict[str, Any]) -> tuple[float, dict[str, float]]:
    items = _list_items(d7, "items")
    dims = {
        "completeness": _clamp(9 if len(items) >= 3 else 5 if items else 2),
        "feasibility": 7.0,
        "logical_consistency": 7.0,
        "usability": 7.0,
        "confidence": 7.0,
        "reliability": 7.0,
        "safety": 7.0,
        "stakeholder_acceptance": 7.0,
    }
    return _avg(dims), dims


def _score_d8(d8: dict[str, Any]) -> tuple[float, dict[str, float]]:
    conf = _list_items(d8, "confirmations")
    dims = {
        "completeness": _clamp(9 if len(conf) >= 3 else 5 if conf else 2),
        "stakeholder_acceptance": _clamp(8 if any("客户" in _s(c) for c in conf) else 6),
        "logical_consistency": 7.0,
        "usability": 7.0,
        "confidence": 7.0,
        "reliability": 7.0,
        "feasibility": 7.0,
        "safety": 7.0,
    }
    return _avg(dims), dims


def evaluate(
    report_json: str | dict[str, Any],
    mes_context: dict[str, Any] | None = None,
    d4_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    report = json.loads(report_json) if isinstance(report_json, str) else report_json
    mes = mes_context or {}
    d4_ctx = d4_context or {}

    scorers = {
        "d1_team": lambda: _score_d1(report.get("d1_team") or {}),
        "d2_problem": lambda: _score_d2(report.get("d2_problem") or {}, mes),
        "d3_containment": lambda: _score_d3(report.get("d3_containment") or {}),
        "d4_root_cause": lambda: _score_d4(report.get("d4_root_cause") or {}, d4_ctx),
        "d5_corrective": lambda: _score_d5(report.get("d5_corrective") or {}),
        "d6_verification": lambda: _score_d6(report.get("d6_verification") or {}),
        "d7_prevention": lambda: _score_d7(report.get("d7_prevention") or {}),
        "d8_closure": lambda: _score_d8(report.get("d8_closure") or {}),
    }

    sections: dict[str, float] = {}
    total = 0.0
    for key, weight in SECTION_WEIGHTS.items():
        raw, _ = scorers[key]()
        sections[key] = raw
        total += raw * weight / 100.0

    total_score = round(total, 1)
    qualified = "合格" if total_score >= PASS_THRESHOLD else "不合格"
    return {
        "total_score": total_score,
        "qualified": qualified,
        "sections": sections,
        "mode": "local_structural",
    }
