"""无 LLM Key 时的本地 stub（对齐 batch L1 结构，便于冒烟）。"""

from __future__ import annotations

import json
from typing import Any


def stub_writer_output(mes_ctx: dict[str, Any], d4_ctx: dict[str, Any]) -> str:
    rule = d4_ctx.get("matched_rule") if isinstance(d4_ctx.get("matched_rule"), dict) else {}
    semantics = rule.get("layer_semantics") if isinstance(rule.get("layer_semantics"), dict) else {}
    process = ""
    pc = d4_ctx.get("process_chain")
    if isinstance(pc, dict):
        process = str(pc.get("occurrence") or "").strip()
    why_chain: list[dict[str, str]] = []
    whys_seed = d4_ctx.get("why_chain_seed") or []
    for i in range(4):
        layer_key = f"l{i + 1}"
        ans = str(semantics.get(layer_key) or "").strip()
        why = ""
        if i < len(whys_seed) and isinstance(whys_seed[i], dict):
            why = str(whys_seed[i].get("why") or "").strip()
        if not ans and i < len(whys_seed) and isinstance(whys_seed[i], dict):
            raw = str(whys_seed[i].get("answer") or "").strip()
            ans = raw if raw.startswith("待") else f"结合 brief 分析，{raw}"
        if ans:
            why_chain.append({"why": why or f"为什么（第{i + 1}层）?", "answer": ans[:500]})
    while len(why_chain) < 4:
        n = len(why_chain) + 1
        why_chain.append(
            {
                "why": f"为什么（第{n}层）?",
                "answer": f"结合{process or '该'}工序与 MES 数据待进一步分析",
            }
        )
    phenomenon = str(d4_ctx.get("defect_phenomenon") or "").strip()
    d2 = mes_ctx.get("d2_problem") if isinstance(mes_ctx.get("d2_problem"), dict) else {}
    skeleton = d4_ctx.get("report_skeleton") if isinstance(d4_ctx.get("report_skeleton"), dict) else {}
    payload = {
        "d1_team": mes_ctx.get("d1_team"),
        "d2_problem": d2,
        "d3_containment": mes_ctx.get("d3_containment"),
        "d4_root_cause": {
            "defect_phenomenon": phenomenon or d2.get("phenomenon") or "待确认",
            "why_chain": why_chain,
        },
        "d5_corrective": skeleton.get("d5_corrective") or {"items": []},
        "d6_verification": skeleton.get("d6_verification") or {"criteria": []},
        "d7_prevention": skeleton.get("d7_prevention") or {"items": []},
        "d8_closure": skeleton.get("d8_closure") or {"confirmations": []},
    }
    return json.dumps(payload, ensure_ascii=False)


def stub_evaluator_output(report_json: str, mes_ctx: dict[str, Any]) -> str:
    """启发式评估 JSON，结构兼容 parse_evaluation_json（dimensions 0–10）。"""
    try:
        report = json.loads(report_json) if report_json else {}
    except json.JSONDecodeError:
        report = {}
    d4 = report.get("d4_root_cause") if isinstance(report.get("d4_root_cause"), dict) else {}
    why = d4.get("why_chain") if isinstance(d4.get("why_chain"), list) else []
    d5 = report.get("d5_corrective") if isinstance(report.get("d5_corrective"), dict) else {}
    d6 = report.get("d6_verification") if isinstance(report.get("d6_verification"), dict) else {}
    d5_ok = len(d5.get("items") or []) >= 2
    d6_ok = len(d6.get("criteria") or []) >= 2
    # 维度均值 ≥8.5 → 节 raw≈85，加权可过合格线（stub 冒烟用）
    dim = 8.6 if len(why) >= 3 and d5_ok and d6_ok else 6.0
    dims = {
        "safety": dim,
        "reliability": dim,
        "feasibility": dim,
        "usability": dim,
        "confidence": dim,
        "stakeholder_acceptance": dim,
        "completeness": dim,
        "logical_consistency": dim,
    }
    sections = {
        k: {
            "dimensions": dims,
            "highlights": ["stub"],
            "issues": [],
            "suggestions": [],
        }
        for k in (
            "d1_team",
            "d2_problem",
            "d3_containment",
            "d4_root_cause",
            "d5_corrective",
            "d6_verification",
            "d7_prevention",
            "d8_closure",
        )
    }
    verdict = "合格" if dim >= 8.5 else "不合格"
    return json.dumps(
        {
            "sections": sections,
            "cross_cutting": {
                "d4_to_d8_chain": dim,
                "mes_traceability": dim,
                "pcb_industry_fit": dim,
                "notes": "stub evaluator（未配置 LLM_API_KEY）",
            },
            "summary": {
                "verdict": verdict,
                "executive_summary": "stub 评估",
                "critical_gaps": [],
                "priority_actions": [],
            },
        },
        ensure_ascii=False,
    )
